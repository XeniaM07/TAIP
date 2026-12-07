# Constraint evidence and timetable benchmark

The original user prompt is the source for extracted rules. In the model workspace, the evidence section shows each rule and its interpreted parameters. The API checks whether its proposed quote occurs exactly in the prompt. A matching excerpt confirms the origin of the text. The user reviews the interpretation before confirming the draft.

Rules that differ from their extracted version display a manual edit label. Missing quotes and proposed quotes absent from the prompt have separate labels. Verification reports link configured rule violations to that evidence and show the involved lessons where available. Structural checks, such as a room collision, can produce findings without a prompt excerpt.

The verification panel also reports lesson compliance for the current schedule. Its numerator counts required lesson occurrences assigned exactly once and uninvolved in hard violations. Its denominator is the confirmed weekly lesson count. A lesson involved in several hard findings loses credit once. Soft penalties are shown separately. The score is unavailable if the checks are incomplete, no lessons are required, or hard failures cannot be accounted for by the lesson score.

## Run the pilot

Run from the repository root in PowerShell.

```powershell
$env:PYTHONPATH = 'src'
python -B -m taip.application.benchmark_cli
```

The offline run checks twenty labelled schedules across ten Romanian prompts in `timetable-pilot-v1`. Each prompt has a valid candidate and a challenge candidate with an expected verdict or soft penalty. The prompts share a small timetable to isolate individual rules. The command exits with a failure if the verifier disagrees with a label.

With the project dependencies and live provider environment already configured, use `--live` to choose a provider. The CLI reads the standard backend model and credential environment, including external `*_API_KEY_FILE` paths. It does not read the Windows launcher's Desktop file directly.

```powershell
python -B -m taip.application.benchmark_cli --live groq --case teacher-unavailable
```

Omit `--case` to run all ten cases, or repeat it to select several. Repeat `--live` to compare providers. Budget two generation calls per provider and case. Offline mode uses no API calls.

Save stdout to retain the JSON report. It includes the dataset version, selected provider model IDs, per-case results and aggregate metrics. Extraction precision, recall and F1 compare configurable rules to the labels with generated IDs normalized to entity names and slot coordinates. The report counts extraction errors separately. A metric is null if its denominator is zero. In the solver experiment, every provider receives the same reference input for each case. The report records provider errors, verification verdicts, hard violations, soft penalties and candidate assignments for inspection.

The reference checks measure whether the verifier matches the labelled examples. Live statuses count how many generated schedules the verifier accepts or rejects. A broader evaluation of verifier accuracy on live outputs would require independently labelling a sample of those outputs.
