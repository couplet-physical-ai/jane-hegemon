import json, os, yaml, litellm
from litellm.utils import return_raw_request
from litellm.types.utils import CallTypes
cfg = yaml.safe_load(open(os.environ.get("LITELLM_CONFIG", "litellm-config.yaml")))
row = [m for m in cfg["model_list"] if m["model_name"] == "opus"][0]
mi = {k: v for k, v in row["model_info"].items()}
litellm.register_model({"bedrock/converse/global.anthropic.claude-opus-5-5": {**mi, "litellm_provider": "bedrock_converse"}})
litellm.drop_params = cfg["litellm_settings"].get("drop_params")
os.environ.update(AWS_ACCESS_KEY_ID="AKIAEXAMPLEDUMMY", AWS_SECRET_ACCESS_KEY="dummy", AWS_REGION_NAME="us-east-1")
r = return_raw_request(endpoint=CallTypes.completion, kwargs=dict(
    model=row["litellm_params"]["model"], aws_region_name="us-east-1", max_tokens=8000, reasoning_effort="high",
    messages=[{"role": "system", "content": "You are a lab assistant answering a connectivity check."},
              {"role": "user", "content": [{"type": "text", "text": "Reply with the single word: ready"}]}]))
d = dict(r) if not isinstance(r, dict) else r
print(d.get("raw_request_api_base"))
print(json.dumps(d.get("raw_request_body"), indent=1))
