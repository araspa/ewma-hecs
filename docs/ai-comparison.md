# Does an AI forecast help?

HECS makes its own forecast and battery plan locally. You can ask another model for tomorrow's solar production and household demand, then compare both forecasts with your meters. No AI service is required.

## Is it worth connecting?

**Skip and use local forecasts** is selected on a new installation. Forecasts, charging rules and local planning all work without a provider. A second forecast can help when weather or a change in routine makes recent days a poor guide. It can also repeat the local estimate or make it worse. A paid request can cost more than a small improvement is worth.

There is no reliable percentage for a new installation. HECS reports the change it measures for your own solar and base demand forecasts separately. To try it without changing a schedule, choose **Compare only** by leaving forecast adjustments off.

## Choose a task

Open **Settings → Devices & services → EWMA + HECS → Configure → AI second opinion**. New installations offer this step after phone alerts. Existing installations without a provider get one invitation in Home Assistant. Dismiss it to stay local.

1. Select **Skip and use local forecasts** to skip, or choose an existing Home Assistant [AI Task](https://www.home-assistant.io/integrations/ai_task/). The list shows available data tasks. A conversation agent or an image generator alone won't work.
2. If you need a task, choose **Set up Ollama**, **Set up OpenAI**, **Set up Anthropic** or **Set up Google Gemini**. The guide explains what you need. Open its Home Assistant link in another tab. Go to **Settings → Devices & services → Add integration** and follow the provider prompts. Use the local server address or the provider key there. HECS has no API key field. Enable a task that can generate data, then choose **Return and check for AI tasks** in HECS and select it. You can skip from the guide.
3. You can also choose **Test the selected task before setup**, which sends one fictional forecast to the chosen provider. A successful response shows the provider returned the expected fields. It tells you nothing about accuracy.
4. Read **AI permissions and limits**. Explicitly allow recurring requests to start a comparison. Leave forecast adjustments, reviews and calendar access off for a forecast-only comparison.
5. To stop further scheduled requests, return to **AI second opinion** and choose **Turn off AI**. Requests already sent may have incurred charges.

| Choice | Things to check |
| --- | --- |
| [Ollama](https://www.home-assistant.io/integrations/ollama/) | A local model on your own server can keep data on your network. Check structured output support, hardware load and electricity use. |
| [OpenAI](https://www.home-assistant.io/integrations/openai_conversation/) or [Anthropic](https://www.home-assistant.io/integrations/anthropic/) | Bring your own paid API account. Configure the key, model and provider spending controls in the corresponding service. |
| [Google Gemini](https://www.home-assistant.io/integrations/google_generative_ai_conversation/) | Check [eligibility, regional and data restrictions](https://ai.google.dev/gemini-api/terms) first. The API has professional-use restrictions. Never send personal or sensitive data to unpaid services. Free quotas vary by model and region. |
| Another provider | An enabled Home Assistant task must support structured data. Test with the fictional example first. |

## Set a limit

The default is **31 scheduled requests per calendar month**. Set zero to block them. Each forecast and each optional review uses one request, so a 31-day month can use 62. HECS saves an attempt before sending. A failed request or timeout still counts. A provider change keeps the allowance history. Tests and bill reading are separate user actions outside this allowance.

Enter a conservative cost per request in your Home Assistant currency to estimate fees. Set a monthly estimated spending limit if desired. A zero monetary limit uses the request count alone. Unknown prices stay unknown. Mark a task free only when you know its marginal fee is zero. HECS cannot see your provider invoice, token use or charges for other apps. Set a real account limit with the provider.

## Read the comparison

Open **Energy → Control → Learning and accuracy** after choosing a task.

![Example of a comparison with simulated readings, four error bars, estimated fees and 14 priced days](images/ai-comparison.png)

*Simulated example. The four bars show mean absolute errors over paired days, in kWh. Shorter is better. Select a bar for the sensor and open **Cost model and requests** for the allowance and assumptions.*

At or after 20:30 local time, HECS freezes its own estimates before asking for tomorrow. The next day has to finish before either forecast can be scored. A day when the solar panels were held back for more than half an hour is not scored, because nobody knows how much they could have made. A day is left out when HECS could not tell a car or flexible load apart from house use. The sensor reports paired days and comparable cost days for the last 30 completed days. These counts can differ. Missing hours, uncertain prices or a missing battery plan can leave the cost comparison blank.

### What the percentages mean

HECS compares average absolute errors on the same complete days. It subtracts the AI error from the local error, then divides by the local error and multiplies by 100. A positive result means lower AI error. The display says which way it changed.

For example, a local error of 5 kWh and an AI error of 4 kWh gives **20% lower forecast error**. A rise from 5 to 6 kWh gives **20% higher error**. Both are illustrative. Neither tells you how much money you saved. With no paired days or a zero local error, a percentage is unavailable. You can still compare the absolute errors. Read the day count before relying on a short run.

**Forecast accuracy** uses your metered solar and base demand, excluding separately tracked EVs and flexible loads. The learning score gives recent days more weight. A forecast can win on total error yet lose on solar or demand. HECS checks those two components separately. When at least three earlier matching weekdays are available, a change of at least 25% and 2 kWh in base demand is flagged for review. Check meters and changes in routine before changing a target.

**Estimated financial effect** uses a separate battery simulation. Both plans start with the same projected battery level, prices, battery limits and reserve. The comparison uses a fixed half share for the AI forecast and limits each daily change to 20%. HECS plans both schedules before applying measured hourly production and use, including EVs and flexible loads held fixed. It spreads each hour evenly across its intervals. It accounts for wear and the value of energy left at the end. It cannot observe power that curtailed panels would have produced. The result can differ from a live plan updated through the day.

Estimated net savings deduct the scheduled request costs associated with that window, including attempts on days without a usable answer. After a change of task, calendar or model, only requests made since the change count here. The monthly allowance still counts them all. If any fee is unknown, only the before-fees result is available. A positive difference favours the blended simulation. This comparison does not measure actual savings on a bill.

The cost simulation requires complete days and supported fixed rates. Live prices, demand charges, storm targets or incomplete plans can prevent pricing. The hourly ledger must align with both local midnights. If your time zone puts midnight between UTC hours, automatic forecast comparisons are unavailable. A day with a clock change can have 23 or 25 hours.

## Decide whether to allow adjustments

**Compare only** is the default. Enabling forecast adjustment is a separate choice. Upgrading from an earlier version starts a fresh accuracy comparison because older scores could include partial days. The AI needs at least ten scored days within the past 30 days and lower combined error. It earns at most half the weight. The planner limits each change to 20% and protects any component that fails to improve over ten or more recent pairs. With ten or more priced days and no cost advantage, HECS pauses adjustments. Missing cost evidence does not establish savings. Leave adjustments off if you want to wait for financial evidence.

The local optimiser alone decides the schedule. Device permissions, charging-location checks, manual intent, reserve and Watch only still apply. A change of task, calendar or detectable model starts a fresh accuracy comparison. A provider can change a model behind an unchanged name without reporting it to Home Assistant.

[What gets sent](privacy.md) · [How HECS learns](how-it-learns.md) · [Dashboard](dashboard.md)
