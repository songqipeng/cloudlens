"""Read-only tenant-configured adapters. Clients cannot supply remote URLs."""

from typing import Literal

import requests

from cloudlens.core.enterprise_jobs import https

Name = Literal["grafana", "jira", "zentao", "ldap", "sso"]


def inspect(name: Name, config: dict):
    url = config["url"]
    https(url)
    token = config["token"]
    if not isinstance(token, str) or not token.strip():
        raise ValueError
    headers = {"Token": token} if name == "zentao" else {"Authorization": "Bearer " + token}
    response = requests.get(url, headers=headers, timeout=(3, 8), allow_redirects=False)
    if response.status_code != 200:
        raise ValueError
    data = response.json()
    if name == "jira":
        key, status = data["key"], data["fields"]["status"]["name"]
    elif name == "zentao":
        key, status = str(data["id"]), data["status"]
    elif name == "grafana":
        key, status = data["dashboard"]["uid"], data["dashboard"]["title"]
    elif name == "ldap":
        # LDAP-backed SCIM gateway, single pre-authorized account.
        key, status = data["userName"], "目录账号有效"
        if data["active"] is not True:
            raise ValueError
    elif name == "sso":
        key, status = data["sub"], "身份匹配"
    else:
        raise ValueError
    if (
        not isinstance(key, str)
        or not key.strip()
        or key != config["expected"]
        or not isinstance(status, str)
        or not status.strip()
    ):
        raise ValueError
    return dict(name=name, status=status[:120])
