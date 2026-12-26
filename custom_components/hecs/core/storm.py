# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Fill the battery before a storm, by itself.

HECS already has a storm reserve: while it is on, the battery is filled and kept at
a chosen level. This module turns weather warnings and the forecast that Home
Assistant already holds into that yes or no, so nobody has to remember to switch it.

Everything here is plain text and number work. Nothing is fetched.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from typing import Any

from .ewma import saved_number

LINGER_S = 3600.0  # storms come in bands, so the reserve waits an hour to let go
MAX_TEXTS = 50  # one entity never has more warnings worth reading than this
MAX_TEXT = 300  # a warning's first lines say what it is
MAX_FOUND = 120  # short enough for a dashboard line
PAST_GRACE = timedelta(hours=1)  # an hourly point that started this hour still counts

# Attribute names worth reading, matched as part of the name, case ignored.
_TEXT_KEYS = (
    "headline",
    "title",
    "event",
    "description",
    "awareness_type",
    "awareness_level",
    "severity",
)
# Extra keys worth reading inside a list of warnings.
_ITEM_KEYS = (
    *_TEXT_KEYS,
    "warning",
    "type",
    "short_title",
    "warning_group_type",
    "phase",
)
_EMPTY_STATES = frozenset({"unknown", "unavailable", "none", "0", ""})
_UNREADABLE = frozenset({"unknown", "unavailable"})

# Weather entity states that mean a storm on their own.
_WEATHER_WORDS = {
    "lightning": "Thunderstorms are",
    "lightning-rainy": "Thunderstorms are",
    "hail": "Hail is",
    "exceptional": "Exceptional weather is",
}
# Whole words only: "Galeville" and "Hailey Creek" are places, not weather.
_STORM_WORDS = (
    r"(?:thunderstorms?|cyclones?|hurricanes?|typhoons?|tornado(?:e?s)?"
    r"|severe weather|damaging winds?|destructive winds?|gales?|gale[- ]force"
    r"|storm[- ]force|hail(?:stones?|storms?)?|lightning(?! ridge)|blizzards?"
    r"|ice storms?)"
)
_STORM = re.compile(rf"\b{_STORM_WORDS}\b", re.IGNORECASE)
# "No thunderstorms expected", "no hail or thunderstorms" and "hail is not
# expected" are good news. A list only counts as all good when it ends in "or":
# "no hail, thunderstorms later" still has a storm in it.
_ONE = rf"(?:(?:severe|significant|further|more|any)\s+)*{_STORM_WORDS}"
_NOT = re.compile(
    rf"\b(?:no|nil|not|without)\s+{_ONE}"
    rf"(?:(?:\s*,\s*{_ONE})*\s*,?\s+n?or\s+{_ONE})?\b"
    rf"|\b{_STORM_WORDS}\s+(?:is|are|was|were)\s+(?:not|no longer|unlikely)\b",
    re.IGNORECASE,
)
# "Flight cancellations" and "no longer safe outside" never end a warning.
_OVER = re.compile(
    r"\b(?:cancel(?!lations)|no longer(?! (?:safe|limited|confined)\b)|expired"
    r"|all clear|final warning)",
    re.IGNORECASE,
)
# "The flood watch has been cancelled" says nothing about a storm in the same text. The
# other warnings a sentence names are taken out first: they end the storm only when
# this warning, or a second one joined with "and", is left. "This" and "all" count when
# they stand for a warning, not in "this morning" or "for all rivers".
_SENTENCES = re.compile(r"(?<=[.;!?])(?<!\bSt\.)(?<!\bMt\.)\s+|\n+")
_ELSE = r"(?:floods?|flooding|fires?|bushfires?|marine|coastal|surf)\b"
_KIND = (
    rf"(?:{_ELSE}|(?:heat|heat ?waves?|frosts?|fog|tsunamis?|smoke|dust(?: storms?)?"
    r"|avalanches?|landslides?|graziers)\b)"
)
_NOUN = r"(?:warnings?|alerts?|watch(?:es)?|advisor(?:y|ies))\b"
_IS = r"(?:has|have|is|are|was|were|will)\b"
_WORDS = rf"(?:(?!(?:and|or|storms?)\b|{_IS}|{_NOUN})[\w'-]+\s+)"  # between two of them
_AREA = (  # words that name a part of a country
    r"\b(?i:(?:north|south|east|west|central|inland|coast|district|region|area|zone"
    r"|shire|count(?:y|ies)\b|suburb|valley|town|cit(?:y|ies)\b|hills?\b|ranges?\b"
    r"|plains?\b|island|catchment|parts?\b|metro)\w*)"
)
_OTHER = re.compile(
    rf"(?:\b(?:this|these|all|both)\s+{_WORDS}{{0,3}})?\b{_KIND}"
    rf"(?:\s+{_WORDS}{{0,3}}{_NOUN}(?:\s+(?:and|or)\s+{_NOUN})?)?"
    rf"|\b{_NOUN}\s+(?:for|of|about|to)\s+{_WORDS}{{0,3}}(?!coastal|marine){_KIND}"
    # These are also part of a storm, so they need the word "warning".
    rf"|\b(?:rain(?:fall)?|snow(?:fall)?|ice|cold|wind chill|air quality)\s+"
    rf"{_WORDS}{{0,2}}{_NOUN}|\b{_NOUN}\s+for\s+{_WORDS}{{0,2}}(?:snow|ice)\b",
    re.IGNORECASE,
)
_END = r"(?:cancel\w*|expired?|passed|ended|ceased|lifted|withdrawn|over)"
_SELF = (
    r"\ball clear\b|\bit\b(?=\s+(?:and|or)\b)"
    r"|\b(?:this|these|both|all)\b(?=\W*(?:$|(?:and|or|no longer|event)\b"
    rf"|(?!is to\b){_IS}|{_END}\b))"
)
_NEXT = r"(?:further|any|new|future)\b"
# What ends this warning too in a sentence that names another one ("~").
_THIS_TOO = re.compile(
    rf"{_SELF}|\b(?:this|these|all|both)\s+(?:[\w'-]+\s+){{0,2}}{_NOUN}"
    rf"|^[^~]*\b(?:{_NOUN}|storms?\s+(?:and\b|or\b|{_IS}|{_END}\b))"
    rf"|\band\s+(?:(?!{_NEXT})[\w'-]+\s+){{0,3}}(?:{_NOUN}|storms?\b)",
    re.IGNORECASE,
)
# ... and in one that names no other. Without any of these it is about somebody else
# when it has a subject of its own: "the concert has been cancelled".
# "The severe weather statement" is a warning too, but "boil water notices" are not.
_MESSAGE = r"(?:statements?|notices|bulletins|messages|advices|notifications?)\b"
_NAMED_SO = (  # "... statement for the city has been", not "... for the ferries has been"
    rf"(?=\s*(?:$|[^\w\s])|\s+(?:{_IS}|{_END}\b|issued\b|current\b"
    rf"|(?:for|in|over|across)\s+(?:(?:the|all|parts|of)\s+)*(?:{_AREA}|(?-i:[A-Z][a-z]))))"
)
_STORM_MESSAGE = (
    # "In severe weather notices are" is about other notices.
    r"(?:(?<!\bin )(?<!\bto )(?<!\bafter )(?<!\bduring )"
    rf"\b(?:{_STORM_WORDS}|storms?|(?:special|the|this)\s+weather)\s+"
    rf"(?:(?:warning|information|safety|public|special)\s+)?{_MESSAGE}"
    rf"|\b(?:this|these)\s+{_MESSAGE}(?=\s+{_IS})"
    rf"|\b{_MESSAGE}\s+(?:about|for|of|on)\s+{_STORM_WORDS}\b){_NAMED_SO}"
)
_THIS = re.compile(
    rf"{_SELF}|{_STORM_MESSAGE}|\b(?:it|storms?|threat|danger\w*|risk|severe|winds?|conditions|cells?"
    r"|systems?|emergency|notice|advice|message|bulletin)\b"
    rf"|(?<!\bother )(?<!\bfurther )(?<!\bany )(?<!\bnew )(?<!\bfuture )\b{_NOUN}",
    re.IGNORECASE,
)
_SOMEBODY = re.compile(
    rf"\W*(?!(?:{_IS}|now|and|been|status|update)\b)[^\W\d][\w'-]*\s(?:.*?\s)?{_IS}",
    re.IGNORECASE,
)
# "... and the thunderstorm warning remains" is the storm going on, not its end. It
# only counts as a clause of its own: it has a verb, no word of an end in it, and it
# stops with the sentence or where something else begins.
_NO_END = (  # no word of an end begins here
    r"(?!\b(?:no|not|nor|never|so|too|as well|unlikely|cancel\w*|expired?|passed"
    r"|ended|ceased|eas(?:ed|ing)|weaken\w*|cleared|lifted|withdrawn"
    r"|final warning|all clear)\b|(?<=\bis )over\b|(?<=\bare )over\b)"
)
_SAID = rf"(?:{_NO_END}.)*"
_BUT = r"(?:but|however|while|whilst|although|though)\b"
_GOES_ON = re.compile(
    rf"(?:^|[,:(]|\s[^\w\s]\s|\b(?:and|with|as|because|since|{_BUT})\b)"
    rf"(?>{_SAID}?\b(?:{_STORM_WORDS}|(?:this|these|the|other|a new)\s+warnings?"
    r"|the storms?)\b)"
    rf"{_SAID}?(?:\b(?:remain(?:s|ing)?|continu(?:es?|ing)|stays?|appl(?:y|ies)|stands?"
    r"|still|is|are"
    r"|(?:was|were|been)\s+(?:re-?)?(?:issued|extended|renewed|updated|upgraded)"
    r"|(?:may|might|could|will)\s+(?:still|also|be|develop|occur|bring|cause|affect)"
    # A headline leaves out the "are".
    r"|(?<!\bwas )(?<!\bwere )(?:expected|likely|forecast|possible|developing"
    r"|approaching|imminent)"
    rf"|(?:has|have|is|are|will)\s+not(?:\s+(?:yet|be|been))*(?:\s+{_END}|(?=\W*$)))"
    rf"\b{_SAID}?(?=\W*$|,\s*(?!(?:has|have|is|are|was|were)\b)|\s+{_BUT}"
    r"|\s+and\s+(?:(?!\b(?:have|are|were)\b).)*\b(?:has|is|was)\b"
    rf"|\W*(?:and\s+)?(?:{_NO_END}[\w'-]+\s+){{0,4}}{_ELSE})"
    rf"|\b(?:current|issued|in (?:force|effect))\b(?:{_NO_END}[^,])*"
    r"(?=\W*$|,\s*(?!and\b)[^,]*$))",
    re.IGNORECASE,
)
# A storm warning that is said to be in force. Only a sentence about that very warning
# ends it: "the one for the south has been cancelled" does not.
_IN_FORCE = re.compile(
    r"\b(?:remain|continu|stay|stand|appl(?:y|ies)\b|still\b|in (?:force|effect)\b"
    r"|current|(?:a )?new\b)",
    re.IGNORECASE,
)
# A storm that is still to come, also after an older warning ended.
_TO_COME = re.compile(
    r"\b(?:expected|likely|forecast|possible|develop|approach|imminent|occur|affect"
    r"|will|may|(?<!was )issued|(?:an?|another)\b.*\bissued)",
    re.IGNORECASE,
)
_NOT_NOW = re.compile(r"\b(?:if|eases?|other\s+warnings?)\b", re.IGNORECASE)
_REPLACED = re.compile(
    rf"\b(?:replaced|superseded)\s+(?:by|with)\s+(?:(?!{_KIND})[\w'-]+\s+){{0,4}}"
    rf"{_STORM_WORDS}\b"
    # "The bureau has issued a new severe thunderstorm warning for the hills."
    r"|\b(?:has|have)\s+(?:(?:now|also|since|just)\s+)?(?:re-?)?issued\s+(?:an?|another)\s+"
    rf"(?:(?!{_KIND})[\w'-]+\s+){{0,3}}{_STORM_WORDS}\s+{_NOUN}"
    # Not "a warning all-clear", nor "a warning, which has now ended".
    r"(?![^.;]*\b(?:cancel\w*|all[\s-]clear|ended|over|passed|expired|lifted)\b)",
    re.IGNORECASE,
)
# "Thunderstorms are expected and trains have been cancelled" is the end of trains. What
# an end is said of stands before it, back to where its clause begins, or right after it
# in "has cancelled the market". A comma or an "and" only begins a clause after one that
# is complete: "for the hills and the coast has been cancelled" is one clause.
_JOIN = re.compile(r"[,:;]|\s[^\w\s]\s|\b(?:and|so|as|because|since)\b", re.I)
_NEW_CLAUSE = re.compile(rf"[:;]|\s[^\w\s]\s|\b{_BUT}", re.IGNORECASE)
_COMPLETE = re.compile(
    r"\b(?:remains?|continues?|may|might|could|will|expected|likely|forecast|possible"
    r"|developing|approaching|imminent|current|in (?:force|effect)|still|issued\s*$)\b",
    re.IGNORECASE,
)
_CAUSE = (
    r"\b(?:as|because|due to|owing to|ahead of|before|after|during|by|when|until|under"
    r"|with|following)\b"
)
_WARNING = re.compile(  # a storm, a warning or a word that stands for one
    rf"\b(?:{_STORM_WORDS}\b|{_KIND}|{_NOUN})|{_THIS.pattern}", re.IGNORECASE
)
# Only these can be cancelled. Nobody cancels a storm or strong winds.
_NAMED = re.compile(
    rf"{_SELF}|{_STORM_MESSAGE}|\b(?:it|emergency|notice|advice|message|bulletin)\b"
    rf"|\b{_NOUN}",
    re.IGNORECASE,
)
# "Strong winds mean all ferries": what follows is said of the ferries.
_MEANS = re.compile(
    rf"\b(?:(?:mean(?:s|t|ing)?|forc(?:ed|es|ing)|caus(?:ed?|es|ing))\b(?! by\b)"
    rf"|{_NOUN}\s+(?=(?:the|all|some|most|many)\s))",
    re.IGNORECASE,
)
_REPLACES = re.compile(
    r"\b(?:replac|supersed)(?:es?|ed|ing)\s+(?!by\b|with\b)", re.IGNORECASE
)
_OLDER = re.compile(
    rf"\b(?:earlier|previous|older|old|first)\s+(?:[\w-]+\s+){{0,3}}{_NOUN}",
    re.IGNORECASE,
)
_LAST_NOUN = re.compile(rf".*\b{_NOUN}", re.IGNORECASE)
_EMPTY = re.compile(
    rf"\b(?:{_IS}|(?:had|be|been|being|now|also|already|both|just|today|the|an?|update"
    r"|status|phase|and|so|as|with|since|because)\b|\d+\w*)|\W+",
    re.IGNORECASE,
)
_PASSIVE = re.compile(
    r"\b(?:is|are|was|were|be|been|being|now|all|both)\s+(?:\w+ly\s+)?$", re.IGNORECASE
)
_OBJECT = re.compile(
    rf"(?:s|l?ed|l?ing|lation\s+(?:of|for(?=[^,;:.(]*{_NOUN})))?\s+((?:(?!{_CAUSE}|\b(?:and|{_BUT}))[^,;:.(])+)",
    re.IGNORECASE,
)
_NO_OBJECT = re.compile(
    r"(?:for|in|at|on|from|over|across|effective|today|tonight|this|now|immediately|\d+)\b",
    re.IGNORECASE,
)
# "Stay inside until the warning is cancelled" and "will be cancelled by 5 pm" are not
# ends yet. "Current until 5 pm has been cancelled" is one, and so is "after the storm
# passed the warning was cancelled".
_THE = r"(?:the|this|these|an?|any|all)\b"
_PART_OF_DAY = (
    r"(?:(?:mid-?)?(?:day|night|morning|afternoon|evening)|noon|overnight|dawn|dusk|dark"
    r"|daybreak|nightfall|daylight|sun(?:rise|set|up|down)|(?:first|last)\s+light"
    r"|(?:early|small)\s+hours(?:\s+of)?"
    r"|(?:breakfast|lunch|dinner|night|bed)time|breakfast|lunch|dinner)\b"
)
_DAY_TIME = (  # "issued before dawn has been", up to the word of the end
    rf"(?:the\s+)?{_PART_OF_DAY}(?=\s+(?:(?:tonight|tomorrow|(?:on\s+)?\w+day"
    r"|this\s+(?:morning|afternoon|evening)|(?:for|in|over|across)\s+the\s+\w+)\s+)*"
    rf"(?:{_IS}\s+(?:(?:now|also|already|just|since|been|all|both)\s+)*)?$)"
)
_TIME = (  # and nothing else to wait for: "until 5 pm or the warning is cancelled"
    r"(?:\d|late|early|mid|noon|today|tonight|tomorrow|further|sunset|sunrise"
    r"|(?:the|this)\s+(?:end|early|late|morning|afternoon|evening)|\w+day\b|\w+\s+\d"
    rf"|{_DAY_TIME})"
    r"(?!.*\bor\b)"
)
_ONE_WORD = rf"(?:(?!{_THE}|and\b)[\w'-]+\s+)"
_UNTIL = re.compile(
    rf"\b(?:(?:until|till|unless|if)\s+(?!{_TIME})"
    rf"|(?:after|before|once|when|sure)\s+(?!{_TIME})(?:{_THE}\s+)?(?:{_ONE_WORD}{{0,4}}"
    # "Once the storm has passed and the warning is" waits for the warning too.
    rf"(?:{_NOUN}|(?:has|have|is|are)\s+{_ONE_WORD}{{1,4}}and\b)"
    rf"|{_ONE_WORD}{{0,8}}(?:{_THE}\s+)?$))",
    re.IGNORECASE,
)
_PAUSE = re.compile(rf"[^\w\s'-]|\b{_BUT}", re.IGNORECASE)
_WILL = r"\b(?:will|(?<!\d )may(?!\s+\d)|might|can|could|would|should)\b"
_WILL_BE = re.compile(
    rf"(?:{_WILL}\s+|\bto\s+(?=be\b|$))(?:(?!{_IS}|{_NOUN})[\w-]+\s+)*$",
    re.IGNORECASE,
)
# "Wait for the all clear" and "a cancellation will follow" tell of an end to come too.
# These nouns only count as news: "all clear", "the bureau has given the all clear".
_NEWS = re.compile(
    rf"(?:(?:^|[^\w\s]|\b(?:is|are|and|{_BUT}))\s*"
    r"(?:(?:it|this|is|are|now|an?|the|notice|of)\s+)*"
    rf"|\b(?:has|have)\s+(?:\w+\s+){{1,2}}(?:an?|the)\s+|{_NOUN}\s+)$",
    re.IGNORECASE,
)
# "The bureau gave the all clear" is news too, but not when it is that of a bridge or a
# flood, and not when nobody gave it.
_TELL = (
    r"(?:gave|issued|announced|sounded|declared|published|confirmed"
    r"|sent(?:\s+out)?)"
)
_TOLD = re.compile(
    rf"\b{_TELL}\s+(?:(?<=\bgave )(?:us|you|everyone|residents|people)\s+)?(?:an?|the)\s+$",
    re.IGNORECASE,
)
_AT_TIME = (
    r"(?:\s+(?:at|by|on|around|about|just|shortly|soon|early|earlier|late|later|this|last"
    rf"|tonight|now|am|pm|(?>\d\w*(?:[:.]\d\w*)*)|(?!mid)\w+day|{_PART_OF_DAY}"
    r"|(?<=[\dm] )(?:(?-i:[A-Z]{2,5})\b|local\s+time\b)"  # "4 pm CDT"
    r"|(?:after|before)(?=\s+\d)"
    rf"|(?:after|before|in|during|the)(?=\s+(?:the\s+)?(?:(?:early|late)\s+)?{_PART_OF_DAY})"
    r"|(?<=\d )(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*))*"
)
_OF_THIS = re.compile(
    rf"{_AT_TIME}\s*(?:$|[^\w\s]|and\b"
    rf"|for\s+(?:the|this)\s+{_NOUN}"
    rf"|(?:for|after|as|because|when|since)\s+(?:(?:the|this)\s+)?(?:severe\s+)?"
    rf"(?:{_STORM_WORDS}|storms?|winds?|danger)"
    rf"(?=\s*(?:$|[^\w\s])|\s+(?:{_IS}|{_NOUN}|had|pass|eas|mov|weaken|clear|end)))"
    rf"|lation\s+(?:of|for)\s+(?:the|this|these|all)\s+"
    rf"(?:(?:severe|current|weather|storm|{_STORM_WORDS})\s+)*{_NOUN}",
    re.IGNORECASE,
)
_SO_FAR = r"(?:(?!\b(?:and|so|as|because|since)\b).)*"
_NOBODY = re.compile(
    rf"(?:^\W*no\b|\b(?:not|never|nobody|no one|none|neither)\b|{_WILL}){_SO_FAR}"
    rf"\b(?:{_TELL}|given|has|have)\b{_SO_FAR}\b(?:an?|the)\s+$",
    re.IGNORECASE,
)
_COMING = re.compile(
    rf"(?:(?!{_CAUSE}|\b(?:and|{_BUT}))[^,;:.(])*(?:{_WILL}|\b(?:expected|likely|not)\b)",
    re.IGNORECASE,
)
_PLACE = re.compile(
    r"\b(?:for|in|over|across)\s+(?!\d|now\b|today\b|force\b|effect\b|this\b)\w",
    re.IGNORECASE,
)
# "Cancelled for the south" says nothing about the north. An end for one district only
# counts when the warning was for no more than that district.
_IN = r"(?:for|in|over|across|within)\b"
_WHERE = (  # the place itself, up to a verb, a time or a new thought
    rf"{_IN}\s+((?:(?!{_IS}|{_END}\b|\d|(?:issued|current|until|from|at|on|by|as|but"
    r"|because|due|after|while|which|still|remains?|continues?|stays?|applies|extended)\b)"
    r"[\w'./&-]+,?(?:\s+|(?=\W|$)))+)"
)
_ANY_PLACE = re.compile(rf"\b(?={_WHERE})", re.IGNORECASE)
# "4 p.m." is no end of a sentence, unless a new one starts behind it.
_ZONE = r"(?:UTC|[ECMP]T|(?!ACT\b)[A-Z]{2,4}T)\b"  # "4 p.m. CDT", not "4 p.m. SES says"
_IN_FULL = re.compile(rf"(?<=\d)(\s*[ap])\.m\.?(?=(\s+(?:[a-z]|{_ZONE}))?)")
# "Zone 4" is a place with a number, "the area 4 pm" and "the region 26 December" are not.
_NUMBER = (
    r"\d{1,4}\b(?![:.]\d|\s*(?:[ap]\.?m\b|hours?|hrs?|min|days?|weeks?|st\b|nd\b|rd\b|th\b"
    r"|km|mm|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec))"
)
_NUMBERED = re.compile(
    rf"\b(zone|district|region|area|sector|division|ward)s?\s+({_NUMBER}"
    rf"(?:\s*(?:,\s*(?:and\s+)?|&|[-\u2013]|\bto\b|\bthrough\b|\band\b|\bor\b)\s*{_NUMBER})*)",
    re.IGNORECASE,
)
_RANGE = re.compile(r"(\d+)\s*(?:[-\u2013]|to|through)\s*(\d+)", re.IGNORECASE)
_WIDEST_RANGE = 50  # zones; a wider one is not a list of places
_MOST_SPELLED = 250  # letters more; the search gets slow in a much longer text
_LETTERS = str.maketrans("0123456789", "abcdefghij")
_TIME_LAST = re.compile(rf"{_AT_TIME}\W*$", re.IGNORECASE)  # "the city this morning"
# "The Example City area" is Example City. A region is more than its city.
_NAMED_AREA = re.compile(r"(?<=\w)\s+area$")
_NEXT_PLACE = re.compile(rf"(?<!\band )(?<!\bor )(?<!, )\b{_IN}", re.IGNORECASE)
_ITS_PLACE = re.compile(  # "the warning for the south"
    rf"\b(?=(?:{_NOUN}|{_MESSAGE}|{_STORM_WORDS}\b)\)?\s+(?:(?:issued|current|in force)\s+)?"
    rf"{_WHERE})",
    re.IGNORECASE,
)
_END_PLACE = re.compile(  # "cancelled this morning for the south"
    rf"(?:cancell?ed|no longer(?: in (?:force|effect))?|expired|all clear){_AT_TIME}"
    rf"(?:\s+(?!{_IN}|{_NOUN}|(?:and|but|to|of)\b)[\w:-]+){{0,4}}\s+{_WHERE}",
    re.IGNORECASE,
)
_DISTRICT = re.compile(
    _AREA +
    # A name, but not a time or "In Force" in a title.
    r"|\b(?!(?<=\d )(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec))"
    r"(?!(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day|(?:The|This|Now|Force|Effect"
    r"|Morning|Afternoon|Evening|Tonight)\b)[A-Z][a-z]"
)
# "All districts", but not "all districts in the north".
_WHOLE = re.compile(
    r"\b(?:all|whole|entire|every|^the|^your|^our)\s+(?:of\s+)?(?:the\s+)?(?:affected\s+)?"
    r"(?:area|region|district|zone|part|count(?:y|ie))s?\b",
    re.IGNORECASE,
)
# "All suburbs" are all of a city, but not of "the city and the hills" or of a state.
_ALL_TOWNS = re.compile(
    r"(?:all|every)\s+(?:of\s+)?(?:the\s+)?(?:suburbs?|towns?|city|cities)\b"
    r"(?:\s+and\s+(?:suburbs|towns))?(?:\s+(?:today|tonight|now))?\W*$",
    re.IGNORECASE,
)
# "The city" is "Example City" or "the City of Example", but not "Testville and Example
# City".
_NAME = r"(?:(?!(?:and|or|of|as|near|plus|to|with)\b)(?-i:[A-Z])[\w'-]*)"
_TOWN = (
    r"(city|town|village|shire|island|county|valley|hills?|coast|ranges?|plains?"
    r"|catchment)"
)
_SAME_TOWN = re.compile(
    rf"(?:the\s+)?(?:(?:{_NAME}\s+)+{_TOWN}|{_TOWN}\s+of(?:\s+{_NAME})+)\W*"
    r"\n(?:the|your|our)\s+(?:whole\s+)?(?:\1|\2)\W*",
    re.IGNORECASE,
)
_WIDE = re.compile(
    r"\b(?:state|province|territory|country|north|south|east|west|central|inland|coast"
    r"|district|region|area|zone|shire|county|valley|hill|range|plain|island|catchment"
    r"|part)(?!\w*\s+suburbs\b)",
    re.IGNORECASE,
)
_PLACE_WORDS = (  # nothing but a place: "the north of Sample State"
    rf"(?:(?>(?i:the|of|in|within|all|state)\b|[A-Z][a-z][\w'-]*|{_AREA})"
    r"(?:\s+|\W*$))+$"
)
_ALL_PLACES = _PLACE_WORDS.replace("the|of|", "the|and|of|")
# "In Sample State" after "Example City" says where that city lies.
_LIES_IN = re.compile(
    rf"(?<!\b(?i:and))(?<!\b(?i:or))\s+(?i:(?:with)?in)\s+{_PLACE_WORDS}"
)
# "Heavy Rain in Example City": these are no part of a place, also in a title.
_CAUSES = re.compile(
    r"\b(?:(?:heavy|intense|strong|flash)\s+)?(?:flood(?:s|ing)?|rain(?:fall)?|snow(?:fall)?"
    r"|winds?)\b",
    re.IGNORECASE,
)
_TWO = re.compile(r",|\b(?:and|or|as|plus|with)\b", re.IGNORECASE)
_FIRST_WORD = re.compile(
    r"(?m:^)\W*[A-Z]\w*\b(?!\s+(?:is|are|was|were|has|have|and|faces|expects|sees|gets"
    r"|braces|[A-Z]\w*)\b)"
)
_MORE = re.compile(
    r"\b(?:(?:also|too|as well|but|plus|elsewhere|others?|another|same|own|rest)\b"
    r"|near|surround|still|remain|continu)",
    re.IGNORECASE,
)
# "Cancelled except for the hills" leaves the hills. An exception for another warning
# ("~") leaves no storm.
_EXCEPT = re.compile(
    r"\b(?:except\w*|excluding|apart from|aside from|other than|but not"
    r"|all\s+(?:\w+\s+)?(?:but|outside)(?=\s+(?:for|in|the)))\b(?!\s+(?:for\s+)?(?:the\s+)?~)",
    re.IGNORECASE,
)
_ONE_OF = re.compile(r"\b(?:this|these|those|parts?|some|most)\b", re.IGNORECASE)
_SMALL_WORDS = frozenset({"the", "and", "of", "in", "for", "people", "that"})
_FADING = re.compile(
    r"\b(?:if|further|eas(?:e|es|ed|ing)|weaken\w*|was|were|passed|moved|cleared)\b",
    re.IGNORECASE,
)
# "..., continues for the north": the same warning goes on without being named again.
_CARRIES_ON = re.compile(
    rf"(?:^|[,;]|\s[^\w\s]|\b(?:and|{_BUT}))\W*(?:(?:it|is|are|still|also|now)\s+)*"
    r"(?:(?:remains?|continues?|stays?|applies|extended)\s+(?:still\s+)?(?:(?:current"
    rf"|active|valid|in (?:force|effect|place))\b|{_IN})"
    rf"|(?:current|in (?:force|effect))\b(?=\W*$|[,;]|\s+(?:{_IN}|until\b)))",
    re.IGNORECASE,
)
_MARINE = re.compile(
    r"\b(?:marine|coastal waters|local waters|waters|surf)\b", re.IGNORECASE
)
# A warning for the land as well as the sea still counts, even if it mentions surf.
_LAND = re.compile(
    r"\b(?:thunderstorms?|cyclones?|hurricanes?|typhoons?|tornado(?:e?s)?"
    r"|severe weather|damaging winds?|destructive winds?|blizzards?|ice storms?"
    r"|hail(?:stones?|storms?)?)\b",
    re.IGNORECASE,
)
_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


def _wanted(key: Any, words: tuple[str, ...]) -> bool:
    return isinstance(key, str) and any(word in key.lower() for word in words)


def _named(attributes: Mapping[str, Any]) -> list[str]:
    return [
        value
        for key, value in attributes.items()
        if isinstance(value, str) and _wanted(key, _TEXT_KEYS)
    ]


def _is_over(item: Mapping[Any, Any]) -> bool:
    """True when a warning in a list says itself that it is cancelled or expired."""
    return any(
        isinstance(text, str) and _wanted(key, ("phase",)) and _OVER.search(text)
        for key, text in item.items()
    )


def _listed(attributes: Mapping[str, Any]) -> list[str]:
    out: list[str] = []
    for value in attributes.values():
        if not isinstance(value, list | tuple):
            continue
        for item in value:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, Mapping) and not _is_over(item):
                out.extend(
                    text
                    for key, text in item.items()
                    if isinstance(text, str) and _wanted(key, _ITEM_KEYS)
                )
    return out


def _tidy(texts: Iterable[str]) -> list[str]:
    out: list[str] = []
    for text in texts:
        cut = text.strip()[:MAX_TEXT].strip()
        if cut:
            out.append(cut)
        if len(out) >= MAX_TEXTS:
            break
    return out


def warning_texts(
    domain: str, state: str | None, attributes: Mapping[str, Any]
) -> list[str]:
    """Every piece of text worth reading for a storm from one entity."""
    if not isinstance(state, str) or state.strip().lower() in _UNREADABLE:
        return []
    if not isinstance(attributes, Mapping):
        attributes = {}
    word = state.strip()
    if domain == "binary_sensor":
        if word.lower() != "on":
            return []
        name = attributes.get("friendly_name")
        found = [name] if isinstance(name, str) else []
        return _tidy([*found, *_named(attributes)])
    if domain == "sensor":
        own = [] if word.lower() in _EMPTY_STATES or _is_number(word) else [word]
        return _tidy([*own, *_named(attributes), *_listed(attributes)])
    return _tidy([word])


def _goes_on(clause: str) -> bool:
    """True when this clause tells of a storm that is in force or still to come."""
    if _NOT_NOW.search(clause) or (_MARINE.search(clause) and not _LAND.search(clause)):
        return False
    if _STORM.search(clause):
        return bool(_IN_FORCE.search(clause) or _TO_COME.search(clause))
    return bool(_IN_FORCE.search(clause)) and not re.search(_KIND, clause, re.I)


def _kinds(text: str) -> set[str]:
    """The kinds of storm a text names."""
    return {word.lower().rstrip("s") for word in _STORM.findall(text)}


def _clause_before(words: str) -> str:
    """The part of these words that belongs to the clause they stop in."""
    start = max((m.end() for m in _NEW_CLAUSE.finditer(words)), default=0)
    for join in _JOIN.finditer(words, start):
        said = words[start : join.start()]
        since = _LAST_NOUN.sub("", said)
        if _COMPLETE.search(since) or re.match(rf"\W*{_CAUSE}", said, re.I):
            start = join.end()
    return words[start:]


def _was_told(before: str, after: str) -> bool:
    """True when somebody "gave the all clear", and not that of a bridge or a flood."""
    if not _TOLD.search(before) or re.search(
        rf"{_MORE.pattern}|\b(?:new|only|{_BUT})", after, re.I
    ):
        return False
    said = _TIME_LAST.sub("", re.sub(rf"^{_AT_TIME}", "", after, flags=re.I))
    if re.match(rf"\s+(?:for|in|over|across)\s+{_ALL_PLACES}", said):
        return True  # "for the city and the hills at 4:30 pm"
    # "... and the hills are next": a second thought on a storm or a place.
    tail = "".join(re.split(r"[^\w\s:'-]|\band\b", after, maxsplit=1)[1:])
    if _DISTRICT.search(tail) or re.search(rf"\bstorm|{_STORM_WORDS}|{_NOUN}", tail):
        return False
    if _OF_THIS.match(after):
        return True
    # "For the city at 4 pm", but not "for the city markets".
    where = re.sub(rf"^{_AT_TIME}|{_AT_TIME}$", "", _PAUSE.split(after)[0], flags=re.I)
    return re.match(rf"\s+(?:for|in|over|across)\s+{_PLACE_WORDS}", where) is not None


def _is_elsewhere(part: str, end: re.Match[str]) -> bool:
    """True when the end found here is that of trains or a concert, or is yet to come."""
    word, before, after = end[0].lower(), part[: end.start()], part[end.end() :]
    said = _PAUSE.split(before)[-1]
    if _UNTIL.search(said) or _WILL_BE.search(said):
        return True
    is_news = (
        (_NEWS.search(before) or _was_told(before, after))
        and not _NOBODY.search(said)
        and not _COMING.match(after)
    )
    if (word == "all clear" or after.startswith("lation")) and not is_news:
        return True
    if word in ("all clear", "final warning"):
        return bool(_COMING.match(after))
    if word != "expired" and not _PASSIVE.search(before):
        found = _OBJECT.match(after)
        thing = found[1].strip() if found else ""
        if _WARNING.search(thing):
            return False  # "the bureau has cancelled the warning"
        said = re.match(r"s\b|l?ed\b", after) is None  # "cancel" or "cancellation of"
        said = said or bool(re.search(r"\b(?:has|have|had)\s+$", before, re.I))
        if thing and word == "cancel" and said and not _NO_OBJECT.match(thing):
            return True
    if re.search(r"[^\w\s]\s*$", before):
        return False  # "Example Bay - cancelled" stands under the title of a warning
    subject = _clause_before(before)
    if newer := _REPLACES.search(subject):
        by = subject[: newer.start()]
        if _STORM.search(by) or not re.search(_KIND, by, re.I):
            return True  # "this warning replaces the earlier one, which is cancelled"
    subject = _MEANS.split(subject)[-1]
    if word == "cancel" and not _NAMED.search(subject):
        # "Severe weather cancelled" is a title, "thunderstorms hit and trains are" not.
        subject = _WARNING.split(subject)[-1]
        return bool(_EMPTY.sub("", subject))
    return bool(_EMPTY.sub("", subject)) and not _WARNING.search(subject)


def _own_ends(part: str) -> str:
    """The sentence with blanks for every end that is not that of a warning."""
    for end in _OVER.finditer(part):
        if _is_elsewhere(part, end):
            blank = " " * len(end[0])
            part = part[: end.start()] + blank + part[end.end() :]
    return part


def _ends_storm(rest: str, in_force: str) -> bool:
    """True when a sentence with an end in it is about the storm warning itself.

    `in_force` is what the text said so far about a storm warning that goes on.
    """
    left, others = _OTHER.subn("~", rest)
    # Another storm, or another place, does not end the one that goes on.
    another = _PLACE.search(rest) or not _kinds(rest) <= _kinds(in_force)
    if in_force and another and not re.search(_SELF, rest, re.I):
        return False
    if _STORM.search(rest):
        return True
    if others:
        return bool(_THIS_TOO.search(left))
    return bool(_THIS.search(left)) or not _SOMEBODY.match(left)


def _districts(places: Iterable[str]) -> list[set[str]]:
    """The words of each of these places that is only a part of the whole area."""
    return [
        set(re.findall(r"[\w']+", _TIME_LAST.sub("", place).lower())) - _SMALL_WORDS
        for place in places
        if _DISTRICT.search(_WHOLE.sub("", place)) and not _STORM.search(place)
    ]


def _storm_told(parts: list[str], but: int) -> list[str]:
    """The other sentences of a text that tell of a storm and not of its end."""
    return [
        part
        for at, part in enumerate(parts)
        if at != but
        and _STORM.search(_NOT.sub(" ", part))
        and not _FADING.search(part)
        and not (_MARINE.search(part) and not _LAND.search(part))
        and (
            not _OVER.search(part)
            or any(_goes_on(m[0]) for m in _GOES_ON.finditer(part))
        )
    ]


def _one_place(named: str) -> str:
    """The one place these words name, or nothing when they name more than one.

    What it is warned of, the state it lies in and the time are left out.
    """
    while (cut := _NEXT_PLACE.search(named)) and not _districts(
        [_CAUSES.sub(" ", named[: cut.start()])]
    ):
        named = named[cut.end() :]
    if lies := _LIES_IN.search(named):
        named = named[: lies.start()]
    places = [part for part in _NEXT_PLACE.split(named) if _districts([part])]
    if len(places) != 1:
        return ""
    place = _TIME_LAST.sub("", places[0]).strip()
    short = _NAMED_AREA.sub("", place)
    return short if re.search(r"[A-Z][\w'-]*$", short) else place


def _is_all_of_it(text: str, was_for: str, ended: str) -> bool:
    """True when a text is about one place, and the warning ended for all of it."""
    if not (place := _one_place(was_for)):
        return False
    cause = was_for[: was_for.index(place)].lower()
    if _ALL_TOWNS.match(ended):
        text = text.replace(ended, " ")
        if _WIDE.search(place) or not re.match(_PLACE_WORDS, place):
            return False
    elif ended.strip(" .,").lower() != _NEXT_PLACE.split(cause)[
        0
    ].strip() or _TWO.search(place):
        # An end for the rain says nothing about the wind, so the cause is the same.
        end = ended[len(cause) :] if ended.lower().startswith(cause) else ended
        town = _LIES_IN.sub("", end)
        if not (
            _districts([place])[0]
            <= set(re.findall(r"[\w']+", (town if cause else end).lower()))
            or _SAME_TOWN.fullmatch(f"{place}\n{town}")
        ):
            return False
    # Any other place in the text may be one that still has its warning.
    known = "|".join(re.findall(r"[\w']+", was_for))
    left = _WARNING.sub(" ", _FIRST_WORD.sub(" ", text))
    left = re.sub(rf"\b(?:{known})\b", " ", left, flags=re.IGNORECASE)
    return not (_DISTRICT.search(left) or _MORE.search(text))


def _is_partial(rest: str, others: list[str], text: str) -> bool:
    """True when the last end in this sentence may be that of one district only."""
    if _EXCEPT.search(_OTHER.sub("~", rest)) or (others and _OLDER.search(rest)):
        return True
    *before, end = _OVER.finditer(rest)
    its = _ITS_PLACE.findall(rest, before[-1].end() if before else 0)
    found = _END_PLACE.match(rest, end.start())
    after = _TIME_LAST.sub("", found[1]) if found else ""
    if not any(p.search(after) for p in (_DISTRICT, _ONE_OF, _WHOLE, _ALL_TOWNS)):
        after = ""  # "in the latest update" is no place
    where = [after] if after else [_TIME_LAST.sub("", place) for place in its]
    ended = _districts(where)
    if not ended:
        return False
    if any(_ONE_OF.search(place) for place in where):
        return True  # "the warning for this district"
    if not (after or others):
        return False  # the only warning in this text, wherever it was for
    # What the warning was for: the first sentence says so, or this one does.
    # In "for heavy rain for people in the hills" only the hills are a place.
    named = _ANY_PLACE.findall(others[0]) if others else its
    was_for = _districts(part for place in named for part in _NEXT_PLACE.split(place))
    if was_for and all(place <= set().union(*ended) for place in was_for):
        return False
    first = next((place for place in named if _districts([place])), "")
    return not _is_all_of_it(text, first, where[-1])


def _spell_numbers(area: re.Match[str]) -> str:
    """Zones 4 and 7 as "Zone Noe and Zone Noh", so that each one is a name."""
    kind = area[1].capitalize()
    numbers = map(int, re.findall(r"\d+", _RANGE.sub(_every_number, area[2])))
    names = (f"{kind} No{str(n).translate(_LETTERS)}" for n in dict.fromkeys(numbers))
    return " and ".join(names)


def _every_number(ends: re.Match[str]) -> str:
    """The range "4 to 6" as "4 5 6"."""
    first, last = int(ends[1]), int(ends[2])
    if not first <= last <= first + _WIDEST_RANGE:
        return ends[0]
    return " ".join(str(n) for n in range(first, last + 1))


def _is_ended(text: str) -> bool:
    """True when the last word of a text on its storm warning is that it is over.

    An end counts unless it is plainly the end of something else, and a storm that is
    said to go on after it counts again.
    """
    ended, in_force, ended_now = False, "", False
    text = _IN_FULL.sub(lambda m: m[1] + ("m" if m[2] else "m."), text)
    spelled = _NUMBERED.sub(_spell_numbers, text)
    if len(spelled) <= len(text) + _MOST_SPELLED:
        text = spelled
    parts = [_own_ends(part) for part in _SENTENCES.split(text)]
    for at, part in enumerate(parts):
        carries_on = ended_now and _CARRIES_ON.match(part) is not None
        going = [m for m in _GOES_ON.finditer(part) if _goes_on(m[0])]
        in_force += " ".join(m[0] for m in going if _IN_FORCE.search(m[0]))
        # Blanks keep every word where it was.
        rest = _GOES_ON.sub(lambda m: " " * len(m[0]), part)
        end = max((m.start() for m in _OVER.finditer(rest)), default=-1)
        ended_now = end >= 0 and _ends_storm(rest, in_force)
        if ended_now and not _is_partial(
            rest, _storm_told(parts, at), "\n".join(parts)
        ):
            ended = not (_REPLACED.search(rest) or _CARRIES_ON.search(rest, end))
        else:
            end = -1
        carries_on = carries_on or _REPLACED.search(rest) is not None
        if (going and going[-1].start() > end) or (end < 0 and carries_on):
            ended = False
    return ended


def storm_in(texts: Iterable[str]) -> str | None:
    """The first text that means a storm that can cut the power, or None."""
    for text in texts:
        if not isinstance(text, str):
            continue
        clean = text.strip()[:MAX_TEXT]
        if clean.lower() in _WEATHER_WORDS:
            return clean[:MAX_FOUND]
        said = _NOT.sub(" ", clean)  # what is left once the good news is taken out
        if not _STORM.search(said) or _is_ended(clean):
            continue
        if _MARINE.search(clean) and not _LAND.search(said):
            continue
        return clean[:MAX_FOUND]
    return None


def _when(moment: datetime) -> str:
    return f"{_DAYS[moment.weekday()]} {moment:%H:%M}"


def _sentence(moment: datetime, gust: float | None, condition: str | None) -> str:
    if gust is not None:
        return f"Gusts of {gust:.0f} km/h are forecast for {_when(moment)}"
    words = _WEATHER_WORDS[str(condition)]
    return f"{words} forecast for {_when(moment)}"


def gust_ahead(
    forecast: Iterable[tuple[datetime, float | None, str | None]],
    now: datetime,
    *,
    gust_kmh: float = 90.0,
    hours: float = 36.0,
) -> str | None:
    """A sentence about the first strong gust or storm in the forecast, or None."""
    start, end = now - PAST_GRACE, now + timedelta(hours=hours)
    best: tuple[datetime, float | None, str | None] | None = None
    for point in forecast:
        moment, gust, condition = point
        if not isinstance(moment, datetime):
            continue
        if (moment.tzinfo is None) != (now.tzinfo is None):
            continue
        if not start <= moment <= end:
            continue
        strong = (
            gust
            if isinstance(gust, int | float) and isfinite(gust) and gust >= gust_kmh
            else None
        )
        word = condition.strip().lower() if isinstance(condition, str) else None
        stormy = word if word in _WEATHER_WORDS else None
        if strong is None and stormy is None:
            continue
        if best is None or moment < best[0]:
            best = (moment, strong, stormy)
    return None if best is None else _sentence(*best)


@dataclass
class StormWatch:
    """Holds the storm reserve on for an hour after the last sign of a storm."""

    found_at: float | None = None
    text: str | None = None

    def update(self, ts: float, found: str | None) -> None:
        """Note what was found now: a sentence, or None for nothing."""
        if self.found_at is not None:
            # Noted while the clock was ahead. The hour starts now at the latest.
            self.found_at = min(self.found_at, ts)
        if isinstance(found, str) and found.strip():
            self.found_at, self.text = ts, found.strip()[:MAX_FOUND]

    def on(self, ts: float) -> bool:
        """True while a storm was seen within the last hour."""
        return self.found_at is not None and ts - self.found_at < LINGER_S

    def reason(self, ts: float) -> str | None:
        """The last sentence found while on, or None when off."""
        return self.text if self.on(ts) else None

    def dump(self) -> dict[str, Any]:
        """State worth keeping across a restart."""
        return {"found_at": self.found_at, "text": self.text}

    def load(self, data: Any) -> None:
        """Restore, ignoring anything malformed."""
        if not isinstance(data, dict):
            return
        found_at = saved_number(data.get("found_at"), float("nan"))
        text = data.get("text")
        if isfinite(found_at) and isinstance(text, str) and text.strip():
            self.found_at, self.text = found_at, text.strip()[:MAX_FOUND]
        else:
            self.found_at = self.text = None
