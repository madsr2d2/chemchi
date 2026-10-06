# Skill evaluations

Scenario evaluations for the shipped orcamon skill. Each JSON file is one
scenario in Anthropic's skill-evaluation format: `skills`, `query`, `files`
and `expected_behavior`, plus a `setup` that describes the synthetic tree
the scenario runs against.

They are run by hand: install the skill in a fresh Claude session
(`orcamon skill install`), build the tree the `setup` describes, ask the
`query`, and judge the answer against `expected_behavior`.

No runner exists yet: nothing here is executed by the test suites.
