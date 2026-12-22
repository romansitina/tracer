# Working on Tracer

The marketplace loads [skills/tracer](skills/tracer). Both the CLI and the HTML renderer use only the Python standard library. Run the tests from the repository root with Python 3.9+ on macOS or Linux and a recent Node.js with the built-in test runner.

```sh
python3 -B -m unittest discover -s tests
node --test tests/test_*.js
```

Run `python3 package_skill.py` after a skill change. Update its file list when adding a runtime file. The archive contains only the skill and license. Keep the two copies of the MIT license identical and retain the notice in the standalone HTML template.

## Refreshing the public example

The Pages site is served from `docs/`. The renderer embeds the full trace and every valid review in the HTML. Check the complete history and source links before publishing a new example. Keep private runs in a separate workspace.

To regenerate a public report from its existing log and saved review, use the bundled CLI and copy the output to the matching Pages file.

```sh
run=babis
report=$(python3 skills/tracer/scripts/tracer --trace "examples/$run" show --offline)
cp "$report" "docs/$run.html"
```

The homepage opens `babis.html`. Check the README links to the map, challenge, conclusion and review. Refresh the map screenshot and the screenshot of the devil’s advocate if the UI changes.

Preview the report locally with `python3 -m http.server 8000 --bind 127.0.0.1 --directory docs`. Open [the local homepage](http://127.0.0.1:8000/) and check the map, playback, agent filtering, issue links and mobile layout.
