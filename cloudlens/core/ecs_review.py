"""Opt-in ECS review markers. No arbitrary keys, values or lifecycle commands."""

import hashlib
import json
import re

from cloudlens.core.enterprise_jobs import settings


def targets(org, account):
    policy = settings(org).get("ecs_review")
    if not account or not isinstance(policy, dict) or policy.get("account") != account:
        return []
    ids = policy.get("instances")
    region = policy.get("region")
    if not isinstance(ids, list) or not isinstance(region, str) or not re.fullmatch("[a-z][a-z0-9-]{2,31}", region):
        return []
    return [region + "/" + iid for iid in ids if isinstance(iid, str) and re.fullmatch("i-[a-z0-9]{6,40}", iid)]


def binding(config, target, action):
    identity = [config.name, config.access_key_id, target, action]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def apply(org, config, target, action, client=None):
    from aliyunsdkcore.client import AcsClient
    from aliyunsdkecs.request.v20140526.ListTagResourcesRequest import ListTagResourcesRequest
    from aliyunsdkecs.request.v20140526.TagResourcesRequest import TagResourcesRequest
    from aliyunsdkecs.request.v20140526.UntagResourcesRequest import UntagResourcesRequest

    if config.provider != "aliyun" or target not in targets(org, config.name) or action not in ("add", "remove"):
        raise ValueError("Invalid ECS policy")
    region, iid = target.split("/")
    client = client or AcsClient(config.access_key_id, config.access_key_secret, region, auto_retry=False, connect_timeout=3, timeout=10)
    key = "cloudlens-review-" + org

    def call(req):
        req.set_protocol_type("https")
        req.set_accept_format("json")
        req.set_ResourceType("instance")
        req.set_ResourceIds([iid])
        return json.loads(client.do_action_with_exception(req))

    def present():
        data = call(ListTagResourcesRequest())
        if data.get("NextToken"):
            raise ValueError("Incomplete tag list")
        tags = data["TagResources"]["TagResource"]
        values = [t["TagValue"] for t in tags if t["TagKey"] == key and t["ResourceId"] == iid]
        if values and values != ["pending"]:
            raise ValueError("Existing label conflict")
        return bool(values)

    if present() == (action == "add"):
        return "already"
    if action == "add":
        req = TagResourcesRequest()
        req.set_Tags([{"Key": key, "Value": "pending"}])
    else:
        req = UntagResourcesRequest()
        req.set_TagKeys([key])
    call(req)
    if present() != (action == "add"):
        raise ValueError("Pending verification")
    return "verified"
