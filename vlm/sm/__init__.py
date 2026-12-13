"""The look skill's SageMaker pipeline (D61, docs/concepts/vlm-skill.md): role, upload, request, preflight, submit,
wait, meter, finalize, register, eval-only jobs. Stdlib only at import; boto3 is imported lazily (`config.clients`), and
every function takes its AWS clients as arguments, so tests run on in-memory fakes."""
