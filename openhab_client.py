import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import ijson
import requests

from models import (
    MAX_HISTORY_SAMPLES,
    ConfigStatusMessage,
    EnrichedItemChannelLinkDTO,
    FirmwareDTO,
    FirmwareStatusDTO,
    HistorySample,
    Item,
    ItemChannelLinkDTO,
    ItemHistory,
    ItemMetadata,
    ItemUpdate,
    PaginatedItems,
    PaginatedThings,
    PaginationInfo,
    Rule,
    Thing,
    ThingDTO,
    ThingStatusInfo,
)
from thing_credentials import ThingCredentials


class OpenHABClient:
    """Client for interacting with the openHAB REST API"""

    def __init__(
        self,
        base_url: str,
        api_token: Optional[str] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()

        # Set up authentication
        if api_token:
            self.session.headers.update({"Authorization": f"Bearer {api_token}"})
        elif username and password:
            self.session.auth = (username, password)

    def list_items(
        self,
        page: int = 1,
        page_size: int = 15,
        sort_order: str = "asc",
        filter_tag: Optional[str] = None,
        filter_type: Optional[str] = None,
        filter_name: Optional[str] = None,
        filter_label: Optional[str] = None,
    ) -> PaginatedItems:
        """List items with pagination and optional filtering."""
        if page < 1:
            raise ValueError("page must be greater than or equal to 1")
        if page_size < 1:
            raise ValueError("page_size must be greater than or equal to 1")

        sort_order_normalized = sort_order.lower()
        if sort_order_normalized not in {"asc", "desc"}:
            raise ValueError("sort_order must be either 'asc' or 'desc'")

        params = {}
        if filter_tag:
            params["tags"] = filter_tag
        if filter_type:
            params["type"] = filter_type

        response = self.session.get(f"{self.base_url}/rest/items", params=params)
        response.raise_for_status()

        raw_items = response.json()
        filtered_items: List[Item] = []

        for item_data in raw_items:
            item_name = item_data.get("name", "")
            item_label = item_data.get("label", "")

            if filter_name and filter_name.lower() not in item_name.lower():
                continue
            if filter_label and filter_label.lower() not in (item_label or "").lower():
                continue

            filtered_items.append(Item(**item_data))

        reverse_sort = sort_order_normalized == "desc"
        filtered_items.sort(
            key=lambda item: (item.name or "").lower(), reverse=reverse_sort
        )

        total_elements = len(filtered_items)
        total_pages = (
            (total_elements + page_size - 1) // page_size if page_size > 0 else 0
        )
        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        paginated_items = filtered_items[start_idx:end_idx]

        pagination = PaginationInfo(
            total_elements=total_elements,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            has_next=end_idx < total_elements,
            has_previous=start_idx > 0,
        )

        return PaginatedItems(items=paginated_items, pagination=pagination)

    def get_item(
        self, item_name: str, metadata: Optional[str] = None
    ) -> Optional[Item]:
        """Get a specific item by name.

        When ``metadata`` is provided it is passed to openHAB as a namespace
        selector (regex or comma-separated list, e.g. ``"semantics,homekit"``
        or ``".*"``) so the returned item includes metadata entries.
        """
        if item_name is None:
            return None

        params = {}
        if metadata is not None:
            params["metadata"] = metadata

        try:
            response = self.session.get(
                f"{self.base_url}/rest/items/{item_name}", params=params
            )
            response.raise_for_status()
            return Item(**response.json())
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 404:
                return None
            raise

    def create_item(self, item: Item) -> Item:
        """Create a new item"""
        if not item.name:
            raise ValueError("Item must have a name")

        optional_fields = {"category", "groupType", "function"} - item.model_fields_set
        payload = item.model_dump(exclude={"metadata"} | optional_fields)

        response = self.session.put(
            f"{self.base_url}/rest/items/{item.name}", json=payload
        )
        response.raise_for_status()

        # Get the created item
        return self.get_item(item.name)

    def update_item(self, item_name: str, item: ItemUpdate) -> Item:
        """Update an existing item"""
        # Get current item to merge with updates
        current_item = self.get_item(item_name)
        if not current_item:
            raise ValueError(f"Item with name '{item_name}' not found")

        writable = set(ItemUpdate.model_fields)
        payload = current_item.model_dump(include=writable, exclude_unset=True)
        changes = item.model_dump(include=writable, exclude_unset=True)
        if "type" in changes and not changes["type"]:
            raise ValueError("Item type cannot be empty")
        payload.update(changes)
        payload["name"] = item_name

        response = self.session.put(
            f"{self.base_url}/rest/items/{item_name}", json=payload
        )
        response.raise_for_status()

        # Get the updated item
        return self.get_item(item_name)

    def delete_item(self, item_name: str) -> bool:
        """Delete an item"""
        response = self.session.delete(f"{self.base_url}/rest/items/{item_name}")

        if response.status_code == 404:
            raise ValueError(f"Item with name '{item_name}' not found")

        response.raise_for_status()
        return True

    def list_links(
        self, channel_uid: Optional[str] = None, item_name: Optional[str] = None
    ) -> List[EnrichedItemChannelLinkDTO]:
        """List item-channel links, optionally filtered by channel UID or item name."""
        params = {}
        if channel_uid:
            params["channelUID"] = channel_uid
        if item_name:
            params["itemName"] = item_name

        response = self.session.get(f"{self.base_url}/rest/links", params=params)
        response.raise_for_status()
        return [EnrichedItemChannelLinkDTO(**link) for link in response.json()]

    def get_link(
        self, item_name: str, channel_uid: str
    ) -> Optional[EnrichedItemChannelLinkDTO]:
        """Get a specific item-channel link"""
        if not item_name or not channel_uid:
            return None

        try:
            response = self.session.get(
                f"{self.base_url}/rest/links/{item_name}/{quote(channel_uid, safe='')}"
            )
            response.raise_for_status()
            return EnrichedItemChannelLinkDTO(**response.json())
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 404:
                return None
            raise

    def create_or_update_link(
        self,
        item_name: str,
        channel_uid: str,
        link_data: Optional[ItemChannelLinkDTO] = None,
    ) -> bool:
        """Create or update an item-channel link"""
        if not item_name or not channel_uid:
            raise ValueError("Item name and channel UID are required")

        # If no link data provided, create minimal link
        if link_data is None:
            payload = {
                "itemName": item_name,
                "channelUID": channel_uid,
            }
        else:
            payload = link_data.dict()

        response = self.session.put(
            f"{self.base_url}/rest/links/{item_name}/{quote(channel_uid, safe='')}",
            json=payload,
        )
        response.raise_for_status()
        return True

    def delete_link(self, item_name: str, channel_uid: str) -> bool:
        """Delete a specific item-channel link"""
        if not item_name or not channel_uid:
            raise ValueError("Item name and channel UID are required")

        response = self.session.delete(
            f"{self.base_url}/rest/links/{item_name}/{quote(channel_uid, safe='')}"
        )

        if response.status_code == 404:
            raise ValueError(
                f"Link between item '{item_name}' and channel '{channel_uid}' not found"
            )

        response.raise_for_status()
        return True

    def get_orphan_links(self) -> List[EnrichedItemChannelLinkDTO]:
        """Get orphaned item-channel links (links to non-existent channels)"""
        response = self.session.get(f"{self.base_url}/rest/links/orphans")
        response.raise_for_status()
        return [EnrichedItemChannelLinkDTO(**link) for link in response.json()]

    def purge_orphan_links(self) -> bool:
        """Remove all orphaned item-channel links"""
        response = self.session.post(f"{self.base_url}/rest/links/purge")
        response.raise_for_status()
        return True

    def delete_all_links_for_object(self, object_name: str) -> bool:
        """Delete all links for a specific item or thing"""
        if not object_name:
            raise ValueError("Object name (item name or thing UID) is required")

        response = self.session.delete(f"{self.base_url}/rest/links/{object_name}")
        response.raise_for_status()
        return True

    def update_item_state(self, item_name: str, state: str) -> Item:
        """Update just the state of an item"""
        # Check if item exists
        if not self.get_item(item_name):
            raise ValueError(f"Item with name '{item_name}' not found")

        response = self.session.put(
            f"{self.base_url}/rest/items/{item_name}/state",
            data=state,
            headers={"Content-Type": "text/plain"},
        )
        response.raise_for_status()

        # Get the updated item
        return self.get_item(item_name)

    def send_command(self, item_name: str, command: str) -> bool:
        """Send a command and report whether openHAB accepted it."""
        if not re.fullmatch(r"[A-Za-z0-9_]+", item_name):
            raise ValueError("A valid Item name is required")
        response = self.session.post(
            f"{self.base_url}/rest/items/{item_name}",
            data=command,
            headers={"Content-Type": "text/plain"},
        )
        response.raise_for_status()
        return True

    def get_item_persistence(
        self,
        item_name: str,
        start: datetime,
        end: datetime,
        raw: bool = False,
        limit: int = 100,
        service_id: Optional[str] = None,
    ) -> ItemHistory:
        """Read a bounded chronological prefix of an Item's persisted history."""
        if not re.fullmatch(r"[A-Za-z0-9_]+", item_name):
            raise ValueError("A valid Item name is required")
        if start.utcoffset() is None or end.utcoffset() is None:
            raise ValueError("Start and end must include a timezone")
        start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
        if start >= end:
            raise ValueError("Start must precede end")
        if not 1 <= limit <= MAX_HISTORY_SAMPLES:
            raise ValueError(f"Limit must be between 1 and {MAX_HISTORY_SAMPLES}")

        # Ask for one extra point to distinguish exact fits from truncated history.
        scan_limit = limit if raw else 1000
        params = {
            "starttime": start.isoformat(),
            "endtime": end.isoformat(),
            "page": 0,
            "pagelength": scan_limit + 1,
        }
        if service_id is not None:
            params["serviceId"] = service_id
        samples = []
        size = 2  # JSON array brackets
        max_bytes = 64 * 1024

        def append_if_fits(sample: HistorySample) -> bool:
            nonlocal size
            if len(samples) >= limit or len(sample.state) > max_bytes:
                return False
            size += len(sample.model_dump_json().encode("utf-8")) + bool(samples)
            if size > max_bytes:
                return False
            samples.append(sample)
            return True

        truncated = False
        previous = None
        repeated_end = None
        # Some persistence services ignore pagelength. Stop reading their response
        # as soon as the scan or output budget is exhausted.
        with self.session.get(
            f"{self.base_url}/rest/persistence/items/{item_name}",
            params=params,
            timeout=15,
            stream=True,
        ) as response:
            response.raise_for_status()
            response.raw.decode_content = True
            for index, point in enumerate(ijson.items(response.raw, "data.item")):
                if index == scan_limit:
                    truncated = True
                    break
                sample = HistorySample(**point)
                if not raw and previous is not None and sample.state == previous.state:
                    repeated_end = sample
                else:
                    repeated_end = None
                    if not append_if_fits(sample):
                        truncated = True
                        break
                previous = sample
        if repeated_end is not None and not append_if_fits(repeated_end):
            truncated = True
        return ItemHistory(name=item_name, data=samples, truncated=truncated)

    def get_item_metadata(
        self, item_name: str, namespace: Optional[str] = None
    ) -> Dict[str, ItemMetadata]:
        """Get metadata for an item.

        When ``namespace`` is omitted, all namespaces are returned.
        """
        if not item_name:
            raise ValueError("Item name is required")

        metadata_selector = namespace if namespace is not None else ".*"
        response = self.session.get(
            f"{self.base_url}/rest/items/{item_name}",
            params={"metadata": metadata_selector},
        )
        if response.status_code == 404:
            raise ValueError(f"Item with name '{item_name}' not found")

        response.raise_for_status()
        metadata = {
            metadata_namespace: ItemMetadata(**metadata_entry)
            for metadata_namespace, metadata_entry in response.json()
            .get("metadata", {})
            .items()
        }

        if namespace is not None and namespace not in metadata:
            raise ValueError(
                f"Metadata namespace '{namespace}' for item '{item_name}' not found"
            )

        return metadata

    def set_item_metadata(
        self,
        item_name: str,
        namespace: str,
        value: str,
        config: Optional[Dict[str, Any]] = None,
    ) -> ItemMetadata:
        """Add or update item metadata in a namespace."""
        if not item_name:
            raise ValueError("Item name is required")
        if not namespace:
            raise ValueError("Namespace is required")

        payload: Dict[str, Any] = {"value": value, "config": config or {}}

        metadata_url = (
            f"{self.base_url}/rest/items/{item_name}/metadata/"
            f"{quote(namespace, safe='')}"
        )
        response = self.session.put(metadata_url, json=payload)

        if response.status_code == 404:
            raise ValueError(f"Item with name '{item_name}' not found")

        response.raise_for_status()

        # openHAB returns 201 Created with an empty body on new namespaces,
        # and 200 OK with the updated entry on updates. Echo the input back
        # when there is no body.
        if response.status_code == 201 or not response.content:
            return ItemMetadata(**payload)
        return ItemMetadata(**response.json())

    def delete_item_metadata(self, item_name: str, namespace: str) -> bool:
        """Remove an item's metadata from a namespace."""
        if not item_name:
            raise ValueError("Item name is required")
        if not namespace:
            raise ValueError("Namespace is required")

        metadata_url = (
            f"{self.base_url}/rest/items/{item_name}/metadata/"
            f"{quote(namespace, safe='')}"
        )
        response = self.session.delete(metadata_url)

        if response.status_code == 404:
            raise ValueError(
                f"Metadata namespace '{namespace}' for item '{item_name}' not found"
            )

        response.raise_for_status()
        return True

    def list_metadata_namespaces(self, item_name: str) -> List[str]:
        """List metadata namespaces defined on an item."""
        if not item_name:
            raise ValueError("Item name is required")

        metadata_url = f"{self.base_url}/rest/items/{item_name}/metadata/namespaces"
        response = self.session.get(metadata_url)
        if response.status_code == 404:
            raise ValueError(f"Item with name '{item_name}' not found")

        response.raise_for_status()
        return sorted(response.json())

    def list_things(
        self,
        page: int = 1,
        page_size: int = 50,
        sort_order: str = "asc",
        filter_uid: Optional[str] = None,
        filter_label: Optional[str] = None,
    ) -> PaginatedThings:
        """List things with pagination and optional filtering."""
        if page < 1:
            raise ValueError("page must be greater than or equal to 1")
        if page_size < 1:
            raise ValueError("page_size must be greater than or equal to 1")

        sort_order_normalized = sort_order.lower()
        if sort_order_normalized not in {"asc", "desc"}:
            raise ValueError("sort_order must be either 'asc' or 'desc'")

        response = self.session.get(f"{self.base_url}/rest/things")
        response.raise_for_status()

        raw_things = response.json()
        filtered_things = []

        for thing_data in raw_things:
            # Remove channels to keep payloads lightweight
            thing_data = dict(thing_data)  # create a shallow copy for safe mutation
            thing_data.pop("channels", None)

            thing_uid = thing_data.get("UID", "")
            thing_label = thing_data.get("label", "")

            if filter_uid and filter_uid.lower() not in thing_uid.lower():
                continue
            if filter_label and filter_label.lower() not in (thing_label or "").lower():
                continue

            filtered_things.append(thing_data)

        reverse_sort = sort_order_normalized == "desc"
        filtered_things.sort(
            key=lambda thing: thing["UID"].lower(), reverse=reverse_sort
        )

        total_elements = len(filtered_things)
        total_pages = (
            (total_elements + page_size - 1) // page_size if page_size > 0 else 0
        )
        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        credentials = ThingCredentials(self.base_url, self.session)
        paginated_things = [
            Thing(**credentials.public_thing(data))
            for data in filtered_things[start_idx:end_idx]
        ]

        pagination = PaginationInfo(
            total_elements=total_elements,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            has_next=end_idx < total_elements,
            has_previous=start_idx > 0,
        )

        return PaginatedThings(things=paginated_things, pagination=pagination)

    def get_thing(self, thing_uid: str) -> Optional[Thing]:
        """Get a specific thing by UID"""
        raw = self._get_raw_thing(thing_uid)
        if raw is None:
            return None
        public = ThingCredentials(self.base_url, self.session).public_thing(raw)
        return Thing(**public)

    def _get_raw_thing(self, thing_uid: str) -> Optional[Dict[str, Any]]:
        if thing_uid is None:
            return None

        try:
            response = self.session.get(
                f"{self.base_url}/rest/things/{quote(thing_uid, safe='')}"
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 404:
                return None
            raise

    def create_thing(self, thing: ThingDTO) -> Thing:
        """Create a new thing"""
        if not thing.UID:
            raise ValueError("Thing must have a UID")

        credentials = ThingCredentials(self.base_url, self.session)
        payload = credentials.prepare_write(thing.model_dump(), {})

        response = self.session.post(f"{self.base_url}/rest/things", json=payload)
        response.raise_for_status()

        # Get the created thing
        return self.get_thing(thing.UID)

    def _prepare_thing_update(self, thing_uid: str, payload: Dict[str, Any]):
        stored = self._get_raw_thing(thing_uid)
        if stored is None:
            raise ValueError(f"Thing with UID '{thing_uid}' not found")
        credentials = ThingCredentials(self.base_url, self.session)
        return credentials.prepare_write(payload, stored)

    def update_thing(self, thing_uid: str, thing: ThingDTO) -> Thing:
        """Update an existing thing"""
        if not thing_uid:
            raise ValueError("Thing UID is required")

        payload = self._prepare_thing_update(
            thing_uid, thing.model_dump(exclude_unset=True)
        )

        response = self.session.put(
            f"{self.base_url}/rest/things/{quote(thing_uid, safe='')}", json=payload
        )
        response.raise_for_status()

        # Get the updated thing
        return self.get_thing(thing_uid)

    def delete_thing(self, thing_uid: str, force: bool = False) -> bool:
        """Delete a thing"""
        if not thing_uid:
            raise ValueError("Thing UID is required")

        params = {}
        if force:
            params["force"] = "true"

        response = self.session.delete(
            f"{self.base_url}/rest/things/{quote(thing_uid, safe='')}", params=params
        )

        if response.status_code == 404:
            raise ValueError(f"Thing with UID '{thing_uid}' not found")

        response.raise_for_status()
        return True

    def update_thing_config(
        self, thing_uid: str, configuration: Dict[str, Any]
    ) -> Thing:
        """Update a thing's configuration"""
        if not thing_uid:
            raise ValueError("Thing UID is required")

        payload = self._prepare_thing_update(
            thing_uid, {"configuration": configuration}
        )
        response = self.session.put(
            f"{self.base_url}/rest/things/{quote(thing_uid, safe='')}/config",
            json=payload["configuration"],
        )
        response.raise_for_status()

        # Get the updated thing
        return self.get_thing(thing_uid)

    def get_thing_config_status(self, thing_uid: str) -> List[ConfigStatusMessage]:
        """Get thing configuration status"""
        if not thing_uid:
            raise ValueError("Thing UID is required")

        try:
            response = self.session.get(
                f"{self.base_url}/rest/things/{quote(thing_uid, safe='')}/config/status"
            )
            response.raise_for_status()
            return [ConfigStatusMessage(**msg) for msg in response.json()]
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 404:
                return []  # Return empty list if thing is not found
            raise

    def set_thing_enabled(self, thing_uid: str, enabled: bool) -> Thing:
        """Set the enabled status of a thing"""
        if not thing_uid:
            raise ValueError("Thing UID is required")

        enabled_str = "true" if enabled else "false"

        response = self.session.put(
            f"{self.base_url}/rest/things/{quote(thing_uid, safe='')}/enable",
            data=enabled_str,
            headers={"Content-Type": "text/plain"},
        )

        if response.status_code == 404:
            raise ValueError(f"Thing with UID '{thing_uid}' not found")

        response.raise_for_status()

        # Get the updated thing
        return self.get_thing(thing_uid)

    def get_thing_status(self, thing_uid: str) -> ThingStatusInfo:
        """Get thing status"""
        if not thing_uid:
            raise ValueError("Thing UID is required")

        try:
            response = self.session.get(
                f"{self.base_url}/rest/things/{quote(thing_uid, safe='')}/status"
            )
            response.raise_for_status()
            return ThingStatusInfo(**response.json())
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 404:
                raise ValueError(f"Thing with UID '{thing_uid}' not found")
            raise

    def get_thing_firmware_status(self, thing_uid: str) -> Optional[FirmwareStatusDTO]:
        """Get thing firmware status"""
        if not thing_uid:
            raise ValueError("Thing UID is required")

        try:
            firmware_status_url = (
                f"{self.base_url}/rest/things/{quote(thing_uid, safe='')}"
                "/firmware/status"
            )
            response = self.session.get(firmware_status_url)
            if response.status_code == 204:
                return None  # No firmware status provided
            response.raise_for_status()
            return FirmwareStatusDTO(**response.json())
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 404:
                raise ValueError(f"Thing with UID '{thing_uid}' not found")
            raise

    def get_available_firmwares(self, thing_uid: str) -> List[FirmwareDTO]:
        """Get available firmwares for a thing"""
        if not thing_uid:
            raise ValueError("Thing UID is required")

        try:
            response = self.session.get(
                f"{self.base_url}/rest/things/{quote(thing_uid, safe='')}/firmwares"
            )
            if response.status_code == 204:
                return []  # No firmwares found
            response.raise_for_status()
            return [FirmwareDTO(**fw) for fw in response.json()]
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 404:
                raise ValueError(f"Thing with UID '{thing_uid}' not found")
            raise

    def list_rules(self, filter_tag: Optional[str] = None) -> List[Rule]:
        """List all rules, optionally filtered by tag"""
        if filter_tag:
            response = self.session.get(f"{self.base_url}/rest/rules?tags={filter_tag}")
        else:
            response = self.session.get(f"{self.base_url}/rest/rules")
        response.raise_for_status()
        return [Rule(**rule) for rule in response.json()]

    def get_rule(self, rule_uid: str) -> Optional[Rule]:
        """Get a specific rule by UID"""
        if rule_uid is None:
            return None

        try:
            response = self.session.get(f"{self.base_url}/rest/rules/{rule_uid}")
            response.raise_for_status()
            return Rule(**response.json())
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 404:
                return None
            raise

    def update_rule(self, rule_uid: str, rule_updates: Dict[str, Any]) -> Rule:
        """Update an existing rule with partial updates"""
        # Check if rule exists
        current_rule = self.get_rule(rule_uid)
        if not current_rule:
            raise ValueError(f"Rule with UID '{rule_uid}' not found")

        # Get the current rule as a dictionary
        current_rule_dict = current_rule.dict()

        # Merge with updates (only updating provided fields)
        for key, value in rule_updates.items():
            if key == "actions" and isinstance(value, list) and len(value) > 0:
                # Handle updating specific actions by ID
                for updated_action in value:
                    if "id" in updated_action:
                        # Find the matching action by ID and update it
                        for i, action in enumerate(current_rule_dict["actions"]):
                            if action["id"] == updated_action["id"]:
                                # Update this specific action
                                current_rule_dict["actions"][i].update(updated_action)
                                break
                        else:
                            # If no matching action found, append it
                            current_rule_dict["actions"].append(updated_action)
                    else:
                        # No ID provided, just append the action
                        current_rule_dict["actions"].append(updated_action)
            else:
                # For other fields, just update directly
                current_rule_dict[key] = value

        # Send update request
        response = self.session.put(
            f"{self.base_url}/rest/rules/{rule_uid}", json=current_rule_dict
        )
        response.raise_for_status()

        # Get the updated rule
        return self.get_rule(rule_uid)

    def update_rule_script_action(
        self, rule_uid: str, action_id: str, script_type: str, script_content: str
    ) -> Rule:
        """Update a script action in a rule"""
        # Prepare the action update
        action_update = {
            "id": action_id,
            "type": "script.ScriptAction",
            "configuration": {
                "type": script_type,  # e.g., "application/javascript"
                "script": script_content,
            },
        }

        # Update the rule with just this action
        return self.update_rule(rule_uid, {"actions": [action_update]})

    def create_rule(self, rule: Rule) -> Rule:
        """Create a new rule"""
        if not rule.uid:
            raise ValueError("Rule must have a UID")

        # Prepare payload
        payload = rule.dict()

        # Send create request
        response = self.session.post(f"{self.base_url}/rest/rules", json=payload)
        response.raise_for_status()

        # Get the created rule
        return self.get_rule(rule.uid)

    def delete_rule(self, rule_uid: str) -> bool:
        """Delete a rule"""
        response = self.session.delete(f"{self.base_url}/rest/rules/{rule_uid}")

        if response.status_code == 404:
            raise ValueError(f"Rule with UID '{rule_uid}' not found")

        response.raise_for_status()
        return True

    def list_scripts(self) -> List[Rule]:
        """List scripts, which are rules without triggers and tagged 'Script'."""
        return self.list_rules(filter_tag="Script")

    def get_script(self, script_id: str) -> Optional[Rule]:
        """Get a script by ID."""
        if script_id is None:
            return None

        return self.get_rule(script_id)

    def create_script(self, script_id: str, script_type: str, content: str) -> Rule:
        """Create a script rule."""
        if not script_id:
            raise ValueError("Script must have an ID")
        if not content:
            raise ValueError("Script content cannot be empty")
        if not script_type:
            raise ValueError("Script type cannot be empty")

        rule = Rule(
            uid=script_id,
            name=script_id,
            tags=["Script"],
            triggers=[],
            actions=[
                {
                    "id": "1",
                    "type": "script.ScriptAction",
                    "configuration": {
                        "type": script_type,  # e.g., "application/javascript"
                        "script": content,
                    },
                }
            ],
        )

        return self.create_rule(rule)

    def update_script(self, script_id: str, script_type: str, content: str) -> Rule:
        """Update a script rule."""
        rule = self.get_rule(script_id)
        # Check if script exists
        if not rule:
            raise ValueError(f"Script with ID '{script_id}' not found")

        return self.update_rule_script_action(
            script_id, rule.actions[0].id, script_type, content
        )

    def delete_script(self, script_id: str) -> bool:
        """Delete a script. A script is a rule without a trigger and tag of 'Script'"""
        return self.delete_rule(script_id)

    def run_rule_now(self, rule_uid: str) -> bool:
        """Run a rule immediately"""
        if not rule_uid:
            raise ValueError("Rule UID cannot be empty")

        # Check if rule exists
        if not self.get_rule(rule_uid):
            raise ValueError(f"Rule with UID '{rule_uid}' not found")

        # Send request to run the rule
        response = self.session.post(f"{self.base_url}/rest/rules/{rule_uid}/runnow")

        if response.status_code == 404:
            raise ValueError(f"Rule with UID '{rule_uid}' not found")

        response.raise_for_status()
        return True
