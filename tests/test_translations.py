import json
from pathlib import Path
import re

from homeassistant.helpers import entity_registry
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.ferroamp.const import CONF_INTERVAL, DOMAIN
from custom_components.ferroamp.sensor import EHUB_SENSOR_CONFIGS

COMPONENT = Path(__file__).parent.parent / "custom_components" / "ferroamp"
LANGUAGES = sorted(p.stem for p in (COMPONENT / "translations").glob("*.json"))


def load(path):
    return json.loads((COMPONENT / path).read_text(encoding="utf-8"))


def placeholders(node, path=""):
    """Map each text's path to the placeholders used in it."""
    if isinstance(node, str):
        return {path: set(re.findall(r"{(\w+)}", node))}
    result = {}
    for key, value in node.items():
        result |= placeholders(value, f"{path}.{key}")
    return result


def test_strings_matches_english():
    assert load("strings.json") == load("translations/en.json")


@pytest.mark.parametrize("language", LANGUAGES)
def test_languages_have_same_keys_and_placeholders(language):
    assert placeholders(load(f"translations/{language}.json")) == placeholders(
        load("translations/en.json")
    )


@pytest.mark.parametrize("expected_lingering_timers", [True])
@pytest.mark.parametrize("language", LANGUAGES)
async def test_sensor_names_are_translated_but_entity_ids_are_not(
    hass, mqtt_mock, language
):
    hass.config.language = language
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"name": "Ferroamp", "prefix": "extapi"},
        options={CONF_INTERVAL: 0},
        unique_id="ferroamp",
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    values = {"val": "1", "L1": "1", "L2": "1", "L3": "1", "pos": "1", "neg": "-1"}
    ehub = {config.key: values for config in EHUB_SENSOR_CONFIGS}
    async_fire_mqtt_message(hass, "extapi/data/ehub", json.dumps(ehub))
    for device in ("sso", "eso", "esm"):
        async_fire_mqtt_message(
            hass, f"extapi/data/{device}", '{"id": {"val": "1"}, "soc": {"val": "1"}}'
        )
    await hass.async_block_till_done(wait_background_tasks=True)

    names = load(f"translations/{language}.json")["entity"]["sensor"]
    entries = entity_registry.async_entries_for_config_entry(
        entity_registry.async_get(hass), entry.entry_id
    )
    # EnergyHub incl. version and control status, SSO, ESO, ESM
    assert len(entries) == len(EHUB_SENSOR_CONFIGS) + 2 + 8 + 10 + 5
    used = set()
    for entity in entries:
        used.add(entity.translation_key)
        phase = re.search(r"_l([123])$", entity.entity_id)
        expected = names[entity.translation_key]["name"]
        if phase:
            expected = expected.replace("{phase}", f"L{phase.group(1)}")
        assert entity.original_name == expected

    # No unused translations
    assert used == set(names)

    entity_ids = {entity.entity_id for entity in entries}
    assert {
        "sensor.ferroamp_grid_power",
        "sensor.ferroamp_grid_power_l1",
        "sensor.ferroamp_inverter_power_active_l3",
        "sensor.ferroamp_sso_1_pv_string_voltage",
        "sensor.ferroamp_eso_1_fault_state",
        "sensor.ferroamp_esm_1_state_of_health",
    } <= entity_ids
