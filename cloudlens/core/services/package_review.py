"""Single-use quantity packages. No assumptions about rolling quotas."""

import json


def packages(config):
    from aliyunsdkbssopenapi.request.v20171214.QueryResourcePackageInstancesRequest import (
        QueryResourcePackageInstancesRequest,
    )

    from cloudlens.core.bill_fetcher import BillFetcher

    client = BillFetcher(config.access_key_id, config.access_key_secret).client
    result = []
    total = None
    for page in range(1, 501):
        req = QueryResourcePackageInstancesRequest()
        req.set_PageSize(20)
        req.set_PageNum(page)
        reply = json.loads(client.do_action_with_exception(req))
        if reply.get("Success") is not True:
            break
        data = reply["Data"]
        if total is None:
            total = int(data["TotalCount"])
        if total != int(data["TotalCount"]) or int(data["PageNum"]) != page:
            break
        batch = data["Instances"]["Instance"]
        result.extend(
            {
                k: r.get(k)
                for k in (
                    "InstanceId",
                    "PackageType",
                    "Status",
                    "TotalAmount",
                    "RemainingAmount",
                    "TotalAmountUnit",
                    "RemainingAmountUnit",
                    "ExpiryTime",
                )
            }
            for r in batch
        )
        if len(result) == total:
            return result
        if not batch:
            break
    raise ValueError("Incomplete package list")
