# Helping out

You do not need to write code to help. The most useful thing is telling us that your
inverter or charger works, or how it does not.

## Tell us about your inverter or charger

Most inverters here were added by reading the source of another integration, not by
testing on the real thing. If yours works, or nearly works, please open
[an inverter report](https://github.com/araspa/ewma-hecs/issues/new?template=inverter.yml).
One evening of testing by you makes it safe for everyone with the same model.

Please test in this order and stop at the first surprise:

1. Leave **Control** off for a day and read the **Plan and reason** sensor.
2. Check that the house, grid, solar and battery numbers match the inverter's own app.
3. While you are at home, after dark, turn **Watch only** off and press **Test the battery control**.
   When **Battery control test** says *Passed*, turn **Control** on and press **Charge battery now**.
4. Watch the inverter's own app. Did it charge? At about the right power?
5. Press **Back to automatic**. Did the battery go back to normal?

## Keep your details out of it

Issues and pull requests are public for good, and editing one does not remove the old
text. Never post tokens, passwords, your address, serial numbers, VINs, or the address
of your Home Assistant. Keep diagnostics and bills private. Use simulated data
to demonstrate a problem.

## Change the code

You need Python 3.14.

```bash
git clone https://github.com/araspa/ewma-hecs
cd ewma-hecs
python3.14 -m venv .venv && source .venv/bin/activate
pip install -r requirements-test.txt pre-commit
pre-commit install
pytest
```

On Windows, run this inside WSL. Home Assistant does not support Windows itself.

Before you open a pull request, run the same checks as the project does:

```bash
ruff format . && ruff check .
mypy custom_components/hecs
yamllint --strict .
pytest
python scripts/privacy_check.py
```

### How the code is arranged

- `custom_components/hecs/core/` is plain Python: prices, learning, planning and the
  rules for charging. It never imports Home Assistant, so it is quick to test.
- Everything else in `custom_components/hecs/` connects that to Home Assistant.
- `inverters.py` holds one short preset for each inverter.

### Add an inverter

Add a `Preset` to `inverters.py`. It lists the entities it needs and the steps for each
mode. Rules:

- There must always be a way back to normal (`SELF_USE`).
- Say in the pull request whether you tested it on real hardware. Only then set
  `tested=True`.
- If the inverter forgets a command after a while, or never does, say so in the docs.

### House rules

- An unknown reading is `None`. It never becomes zero, and it never counts as good news.
- Only turn off what HECS turned on.
- New behaviour is off until somebody turns it on.
- Text that people see is plain English: short words, no jargon.
- Every fix comes with a test that failed before it.

## The licence of what you send

HECS is under the [PolyForm Noncommercial License 1.0.0](LICENSE). When you send a pull
request, a patch or any other code or text for HECS, you agree that it is licensed under the
same terms as the rest of the project. You also agree that the author may offer your
contribution, as part of HECS, under other terms too, including paid or commercial terms, so
that a company can still be given permission to use HECS. You keep the copyright in your work.
You confirm that it is your own work, or that you have the right to give it on these terms,
and that it contains no code copied from another project. If you do not agree, please say so
in the pull request before it is merged.

Keep copyright notices, SPDX identifiers and the [required attribution](NOTICE)
intact. Review the [AI policy](AI_POLICY.md) when using a coding assistant.
Use synthetic examples in contributions and public issues.

## Make a release

1. Change `version` in `manifest.json` and add a section to `CHANGELOG.md`.
2. Merge it, then push a tag: `git tag v1.2.3 && git push origin v1.2.3`.

The release stops when the prices of a plan template are due. Read the pages named in
`custom_components/hecs/plans.py`, correct the prices, and only then move the checked and
last-day dates.

The release workflow runs every check, builds `hecs.zip` and publishes the release.
