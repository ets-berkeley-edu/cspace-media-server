"""Serena's DynamoDB tables (design: Records). Each is <table_prefix>-<name>, on-demand.

In AWS, Terraform creates them (with encryption by the customer-managed KMS key and point-in-time recovery);
create_all() is for local development and tests."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Table:
    name: str
    sort_key: str | None = None
    # Global secondary indexes: index name -> partition key attribute (string)
    indexes: dict[str, str] = field(default_factory=dict)
    ttl_attribute: str | None = None


# Every partition key is the string attribute "pk"; a sort key, where there is one, is "sk".
# pk <tenant>#<blob CSID>; indexed by <tenant>#<media CSID> (requests by Media CSID) and by museum (the servability
# update)
SERVABILITY = Table("servability", indexes={"by_media": "media_key", "by_tenant": "tenant"})
# pk <tenant>#<media CSID>; indexed by museum (the Recalls page, and the servability update's look at recalls)
RECALLS = Table("recalls", indexes={"by_tenant": "tenant"})
REFRESHES = Table("refreshes", sort_key="sk")  # pk <tenant>, sk <refresh ID>
SETTINGS = Table("settings")  # pk <tenant>
ALERTS = Table("alerts", sort_key="sk")  # pk <tenant>, sk <time>
CACHE_INDEX = Table("cache-index")  # pk <tenant>#<blob CSID>#<derivative>
AUDIT = Table("audit", sort_key="sk")  # pk <tenant>, sk <time>#<admin>#<random>
ADMIN_SESSIONS = Table("admin-sessions", ttl_attribute="expires_at")  # pk SHA-256 of the session's token
# pk <tenant>, sk <YYYY-MM-DD>, UTC: one museum's requests in one day, cache hits and misses (issue #96)
REQUEST_COUNTS = Table("request-counts", sort_key="sk")
# pk <tenant>#<blob CSID>#<derivative>, as the cache index: a fetch failure a web task remembers, for Media look up
# (MON-64)
FETCH_FAILURES = Table("fetch-failures", ttl_attribute="expires_at")
# pk <tenant>#<blob CSID>, sk <time>#<random>; indexed by <tenant>#<person's code>: which staff member was sent which
# internal image (viewing.py, MON-129). Personal data: only the app may add to it, and only its own role may read it.
VIEWING_RECORD = Table("viewing-record", sort_key="sk", indexes={"by_person": "person"}, ttl_attribute="expires_at")

ALL = (SERVABILITY, RECALLS, REFRESHES, SETTINGS, ALERTS, CACHE_INDEX, AUDIT, ADMIN_SESSIONS, REQUEST_COUNTS,
       FETCH_FAILURES, VIEWING_RECORD)


def full_name(prefix: str, table: Table) -> str:
    return f"{prefix}-{table.name}"


def create_all(dynamodb: Any, prefix: str) -> list[str]:
    """Create the tables that don't exist yet (a boto3 DynamoDB client). Returns the names created."""
    existing = set(dynamodb.list_tables()["TableNames"])
    created = []
    for table in ALL:
        name = full_name(prefix, table)
        if name in existing:
            continue
        keys = [{"AttributeName": "pk", "KeyType": "HASH"}]
        attributes = [{"AttributeName": "pk", "AttributeType": "S"}]
        if table.sort_key:
            keys.append({"AttributeName": table.sort_key, "KeyType": "RANGE"})
            attributes.append({"AttributeName": table.sort_key, "AttributeType": "S"})
        indexes = [
            {"IndexName": index, "KeySchema": [{"AttributeName": key, "KeyType": "HASH"}],
             "Projection": {"ProjectionType": "ALL"}}
            for index, key in table.indexes.items()
        ]
        attributes += [{"AttributeName": key, "AttributeType": "S"} for key in table.indexes.values()]
        options: dict[str, Any] = {"GlobalSecondaryIndexes": indexes} if indexes else {}
        dynamodb.create_table(TableName=name, KeySchema=keys, AttributeDefinitions=attributes,
                              BillingMode="PAY_PER_REQUEST", **options)
        dynamodb.get_waiter("table_exists").wait(TableName=name)
        if table.ttl_attribute:
            dynamodb.update_time_to_live(TableName=name, TimeToLiveSpecification={
                "Enabled": True, "AttributeName": table.ttl_attribute})
        created.append(name)
    return created


def as_json() -> str:
    """The tables as deploy/terraform/modules/core/tables.json, which Terraform creates them from (dynamodb.tf); a test
    keeps the two in step. After changing a table:
    python -m serena.tables > ../deploy/terraform/modules/core/tables.json"""
    described = {
        table.name: {"sort_key": table.sort_key, "indexes": dict(table.indexes), "ttl_attribute": table.ttl_attribute}
        for table in ALL
    }
    return json.dumps(described, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    print(as_json(), end="")
