import sys
import types
import unittest
from unittest.mock import patch, MagicMock, Mock
import copy
import json

sys.path.insert(0, "biobot")
failing_db = types.SimpleNamespace(get_db_connection=lambda: (_ for _ in ()).throw(OSError("no database")))
with patch.dict(sys.modules, {"config": failing_db, "psycopg2": types.ModuleType("psycopg2"),
                              "psycopg2.extras": types.SimpleNamespace(Json=lambda value: value)}):
    import model_settings


class ModelSettingsTest(unittest.TestCase):
    def test_defaults_apply_when_settings_cannot_be_read(self):
        with patch.object(model_settings, '_cache', {'at':0.0,'models':{},'key':None}), \
             patch.object(model_settings, 'get_db_connection', side_effect=OSError('no database')):
            self.assertEqual(model_settings.model_for("main"), model_settings.ROLES["main"][1])
            self.assertIsNone(model_settings.system_api_key())

    def test_only_text_generation_aliases_are_listed(self):
        keep = ["gpt-6-sol", "gpt-6-luna", "o4-mini", "gpt-4o-mini"]
        drop = ["gpt-6-sol-2026-09-22", "gpt-4o-realtime-preview", "text-embedding-3-small", "gpt-image-1", "whisper-1", "tts-1"]
        self.assertTrue(all(model_settings._chat_model(name) for name in keep))
        self.assertFalse(any(model_settings._chat_model(name) for name in drop))

    def test_official_model_index_parses_model_ids_and_descriptions(self):
        response = Mock(url=model_settings.MODEL_CATALOG_URL, text=(
            "# Models\n- [Example model](/api/docs/models/gpt-6-example.md): Useful for coding.\n"
            "- [Second model](/api/docs/models/gpt-6-other.md): Efficient for routine tasks.\n"
            "- [Untrusted](https://example.com/api/docs/models/gpt-6-fake.md): Ignore this.\n"))
        with patch("requests.get", return_value=response):
            descriptions = model_settings._fetch_official_descriptions()
        self.assertEqual(set(descriptions), {"gpt-6-example", "gpt-6-other"})
        self.assertEqual(descriptions["gpt-6-example"], {"description": "Useful for coding.",
                                                        "description_source": model_settings.MODEL_CATALOG_URL})
        response.url = "https://example.com/models"
        with patch("requests.get", return_value=response), self.assertRaises(ValueError):
            model_settings._fetch_official_descriptions()

    def test_official_model_index_accepts_html_cards(self):
        html = """<a href='/api/docs/models/gpt-6-example'><h3>Example model</h3>
        <p>Useful for coding.</p></a><div><a href='/api/docs/models/gpt-6-other'>Second model</a>
        <p>Efficient for routine tasks.</p></div>"""
        descriptions = model_settings._parse_official_descriptions(html, model_settings.MODEL_CATALOG_URL)
        self.assertEqual(descriptions["gpt-6-example"]["description"], "Useful for coding.")
        self.assertEqual(descriptions["gpt-6-other"]["description"], "Efficient for routine tasks.")

    def test_dated_snapshot_uses_family_prices(self):
        prices = {"gpt-5.4": {"input": 2.5, "cached_input": 0.25, "output": 15}}
        self.assertEqual(model_settings._model_prices("gpt-5.4-2026-03-05", prices), prices["gpt-5.4"])

    def test_snapshot_prices_take_precedence_and_fill_missing_fields(self):
        prices = {"gpt-5.4": {"input": 2.5, "cached_input": 0.25, "output": 15},
                  "gpt-5.4-2026-03-05": {"input": 3, "cached_input": None, "output": 0}}
        self.assertEqual(model_settings._model_prices("gpt-5.4-2026-03-05", prices),
                         {"input": 3, "cached_input": 0.25, "output": 0})

    def test_missing_family_price_is_not_guessed_from_another_model(self):
        prices = {"gpt-5.4": {"input": 2.5, "output": 15}}
        self.assertEqual(model_settings._model_prices("gpt-5.4-pro-2026-03-05", prices),
                         {"input": None, "cached_input": None, "output": None})


class AutomaticModelUpdatesTest(unittest.TestCase):
    @staticmethod
    def model(name, **extra):
        return {"id": name, "input": 2, "cached_input": 0.2, "output": 10,
                "status": "stable", "status_source": "https://developers.openai.com/models",
                "web_search": True, "released_at_source": "https://developers.openai.com/models", **extra}

    def changes(self, candidates, mode="always", role="main", current="gpt-5.6-sol"):
        return model_settings._auto_updates({role: current}, {role: mode}, candidates)

    def test_default_is_documentation_luna_with_updates_opt_in(self):
        self.assertEqual(model_settings.ROLES["documentation"][1], "gpt-6-luna")
        self.assertEqual(model_settings._auto_updates({}, {}, [self.model("gpt-9-sol")]), {})

    def test_newest_same_class_selected_even_if_more_expensive_in_always_mode(self):
        models = [self.model("gpt-5.6-sol"), self.model("gpt-6-sol", input=3),
                  self.model("gpt-6.2-sol", input=4), self.model("gpt-9-astra")]
        self.assertEqual(self.changes(models), {"main": "gpt-6.2-sol"})
        self.assertEqual(self.changes(models, "off"), {})

    def test_old_full_size_and_mini_classifications_are_preserved(self):
        self.assertEqual(self.changes([self.model("gpt-6.2-sol")], current="gpt-5.4-2026-03-05"),
                         {"main": "gpt-6.2-sol"})
        models = [self.model("gpt-5.4-mini"), self.model("gpt-6-sol"), self.model("gpt-7-luna")]
        self.assertEqual(self.changes(models, role="light", current="gpt-4o-mini"), {"light": "gpt-5.4-mini"})

    def test_cheaper_mode_does_not_trade_an_input_decrease_for_output_increase(self):
        current = self.model("gpt-5.6-sol", input=4, cached_input=0.4, output=20)
        cases = [
            ({"input": 2, "output": 21}, False),
            ({"input": 4, "cached_input": 0.4, "output": 20}, True),
            ({"input": 2, "output": None}, False),
            ({"input": 2, "cached_input": None}, False),
            ({"input": 2, "cached_input": 0.5}, False),
            ({"input": 2, "cached_input": 0, "output": 20}, True),
        ]
        for prices, expected in cases:
            with self.subTest(prices=prices):
                result = self.changes([current, self.model("gpt-6.2-sol", **prices)], "cheaper")
                self.assertEqual(bool(result), expected)
        self.assertEqual(self.changes([self.model("gpt-6.2-sol")], "cheaper"), {})

    def test_newest_eligible_cheaper_model_can_skip_a_more_expensive_successor(self):
        models = [self.model("gpt-5.6-sol", input=4, output=20),
                  self.model("gpt-6-sol", input=3), self.model("gpt-6.2-sol", input=5)]
        self.assertEqual(self.changes(models, "cheaper"), {"main": "gpt-6-sol"})

    def test_older_models_previews_and_missing_capabilities_are_skipped(self):
        models = [self.model("gpt-5.4"), self.model("gpt-7-sol", status="preview"),
                  self.model("gpt-8-sol", status=None), self.model("gpt-9-sol", web_search=False),
                  self.model("gpt-10-sol", released_at="2999-01-01")]
        self.assertEqual(self.changes(models), {})
        self.assertEqual(self.changes([self.model("gpt-9-mini", web_search=False)], role="light", current="gpt-4o-mini"),
                         {"light": "gpt-9-mini"})
        self.assertEqual(self.changes([self.model("gpt-9-sol", web_search=False)], role="documentation"), {})

    def test_officially_documented_new_class_name_requires_a_source_and_newer_release(self):
        current = self.model("gpt-5.6-sol", released_at="2026-04-01")
        successor = self.model("gpt-7-newname", model_class="sol", released_at="2026-05-01",
                               use_cases=["general"], use_cases_source="https://developers.openai.com/models")
        self.assertEqual(self.changes([current, successor]), {})
        successor["class_source"] = "https://unverified.example/model"
        self.assertEqual(self.changes([current, successor]), {})
        successor["class_source"] = "https://developers.openai.com/api/docs/models/example"
        self.assertEqual(self.changes([current, successor]), {"main": "gpt-7-newname"})
        successor["released_at"] = "2026-03-01"
        self.assertEqual(self.changes([current, successor]), {})
        self.assertIsNone(model_settings._model_class({"id": "gpt-9"}))

    def database(self, initial):
        state = copy.deepcopy(initial)
        conn, cursor = MagicMock(), MagicMock()
        conn.cursor.return_value.__enter__.return_value = cursor
        cursor.fetchone.return_value = [True]
        patches = [
            patch.object(model_settings, "get_db_connection", return_value=conn),
            patch.object(model_settings, "_read", side_effect=lambda _, key: copy.deepcopy(state.get(key))),
            patch.object(model_settings, "_write", side_effect=lambda _, key, value: state.__setitem__(key, copy.deepcopy(value))),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        return state, cursor

    def test_latest_generation_choices_and_role_recommendations(self):
        source = "https://developers.openai.com/models"
        def item(name, tier, capability, uses=("general",), **extra):
            return self.model(name, model_class=tier, class_source=source,
                              capability_level=capability, capability_source=source,
                              use_cases=list(uses), use_cases_source=source, **extra)
        models = [item("gpt-5.6-sol", "sol", "high"), item("gpt-5-mini", "mini", "fast"),
                  item("gpt-6-sol", "sol", "high"), item("gpt-6.2-sol", "sol", "high"),
                  item("gpt-6-luna", "luna", "balanced"), item("gpt-6-tera", "tera", "fast"),
                  item("gpt-6-astra", "astra", "flagship"),
                  item("gpt-6-code", "sol", "high", ("code_generation",)),
                  item("gpt-6-healthcare", "sol", "high", ("healthcare",)),
                  item("gpt-6-no-search", "luna", "balanced", web_search=False)]
        state, _ = self.database({"models": {"main": "gpt-5.6-sol"}, "openai_catalog": {"models": models}})
        roles = {role["role"]: role for role in model_settings.settings()["roles"]}
        self.assertEqual(set(roles["main"]["choices"]), {"gpt-5.6-sol", "gpt-6.2-sol", "gpt-6-luna", "gpt-6-tera", "gpt-6-astra", "gpt-6-code"})
        self.assertEqual(roles["main"]["recommended_model"], "gpt-6-code")
        self.assertEqual(roles["main"]["model"], "gpt-5.6-sol")
        self.assertEqual(roles["documentation"]["recommended_model"], "gpt-6-luna")
        self.assertEqual(roles["light"]["recommended_model"], "gpt-6-tera")
        self.assertNotIn("gpt-6-code", roles["documentation"]["choices"])

    def test_incomplete_catalog_still_offers_latest_general_aliases(self):
        models = [{"id": name} for name in ("gpt-5.4-mini", "gpt-6-sol", "gpt-6.2-sol", "gpt-6-luna",
                  "gpt-6-tera", "gpt-6-sol-healthcare", "gpt-6-healthcare", "gpt-6-luna-preview")]
        state, _ = self.database({"models": {"main": "gpt-5.6-sol"}, "openai_catalog": {"models": models}})
        roles = {role["role"]: role for role in model_settings.settings()["roles"]}
        self.assertEqual(set(roles["main"]["choices"]), {"gpt-5.6-sol", "gpt-6.2-sol", "gpt-6-luna", "gpt-6-tera"})
        self.assertIn(roles["main"]["recommended_model"], model_settings._role_model_choices("main", models))
        self.assertEqual(roles["main"]["recommendation_basis"], "limited_metadata")
        self.assertEqual(roles["main"]["model"], "gpt-5.6-sol")
        self.assertIn(roles["documentation"]["model"], roles["documentation"]["choices"])

    def test_incomplete_catalog_uses_relative_price_as_default_for_unconfigured_roles(self):
        models = [{"id": name, "input": price, "output": price * 4} for name, price in
                  [("gpt-6-tera", 0.1), ("gpt-6-luna", 0.5), ("gpt-6-sol", 2), ("gpt-6-astra", 10)]]
        state, _ = self.database({"models": {"main": "gpt-5.6-sol"}, "openai_catalog": {"models": models}})
        roles = {role["role"]: role for role in model_settings.settings()["roles"]}
        for role, expected in [("main", "gpt-6-sol"), ("documentation", "gpt-6-luna"), ("light", "gpt-6-tera")]:
            self.assertEqual(roles[role]["recommended_model"], expected)
            self.assertEqual(roles[role]["recommendation_basis"], "relative_price")
            self.assertIsNone(model_settings._recommended_model(role, roles[role]["choices"], models))
        self.assertEqual(roles["main"]["model"], "gpt-5.6-sol")
        self.assertEqual(roles["light"]["model"], "gpt-6-tera")
        for role in roles.values():
            self.assertEqual(role["default"], role["recommended_model"])
        with patch.object(model_settings, "_cache", {"models": state["models"], "catalog": state["openai_catalog"]}), \
             patch.object(model_settings, "_refresh_cache"):
            for role in roles.values():
                self.assertEqual(model_settings.model_for(role["role"]), role["model"])
        self.assertEqual(model_settings._auto_updates({}, {"main": "always"}, models), {})

    def test_model_card_descriptions_use_official_metadata_and_family_fallback(self):
        source = "https://developers.openai.com/models/example"
        models = [self.model("gpt-6-sol", description="Strong at programming and agentic workflows.", description_source=source),
                  self.model("gpt-6-luna", description="Unverified description", description_source="https://example.com/model",
                             use_cases=["general"], use_cases_source=source,
                             capability_level="fast", capability_source=source, web_search_source=source)]
        state, _ = self.database({"models": {"main": "gpt-6-sol-2026-09-01"}, "openai_catalog": {"models": models}})
        with patch.object(model_settings, "_description_seed", return_value={}):
            descriptions = model_settings.settings()["descriptions"]
        self.assertEqual(descriptions["gpt-6-sol"], "Strong at programming and agentic workflows.")
        self.assertEqual(descriptions["gpt-6-sol-2026-09-01"], descriptions["gpt-6-sol"])
        self.assertEqual(descriptions["gpt-6-luna"], "General-purpose model. Fast tier. Web search supported.")
        self.assertIn("No official model description", model_settings._model_description("unknown", {}))

    def test_bundled_reference_describes_actual_current_models_without_refresh(self):
        ids = ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"]
        models = [{"id": model_id, "description": None, "description_source": None} for model_id in ids]
        state, _ = self.database({"models": {"main": "gpt-5.6-sol"}, "openai_catalog": {"models": models}})
        result = model_settings.settings()
        for model_id in ids + ["gpt-5.6-sol"]:
            self.assertEqual(result["descriptions"][model_id], model_settings._description_seed()[model_id]["description"])
        self.assertEqual(set(result["roles"][0]["choices"]), set(ids + ["gpt-5.6-sol"]))
        state["openai_catalog"]["model_descriptions"] = {"gpt-6-luna": {
            "description": "Updated official description.", "description_source": model_settings.MODEL_CATALOG_URL}}
        self.assertEqual(model_settings.settings()["descriptions"]["gpt-6-luna"], "Updated official description.")

    def test_non_openai_metadata_can_drive_choices_and_recommendation(self):
        source = "https://example.com/models"
        def item(name, generation, tier, capability):
            return {"id": name, "official_domain": "example.com", "model_family": "example",
                    "generation": generation, "generation_source": source, "model_class": tier, "class_source": source,
                    "model_type": "text_generation", "model_type_source": source, "use_cases": ["general"],
                    "use_cases_source": source, "capability_level": capability, "capability_source": source,
                    "web_search": True}
        models = [item("old", 1, "small", "balanced"), item("swift", 2, "small", "balanced"),
                  item("expert", 2, "large", "high")]
        self.assertEqual(model_settings._role_model_choices("main", models), ["expert", "swift"])
        self.assertEqual(model_settings._recommended_model("main", ["expert", "swift"], models), "expert")
        self.assertEqual(model_settings._recommended_model("documentation", ["expert", "swift"], models), "swift")

    def test_settings_save_policy_and_explicit_model_atomically_and_return_them(self):
        state, cursor = self.database({"models": {"main": "gpt-5.6-sol"},
            "openai_catalog": {"models": [self.model("gpt-6.2-sol")]}})
        audit = Mock()
        with patch.dict(sys.modules, {"admin_console": types.SimpleNamespace(audit=audit)}):
            model_settings.set_models({"documentation": "gpt-6.2-sol", "updates": {"main": "cheaper"}}, 12)
        self.assertEqual(state["models"], {"main": "gpt-5.6-sol", "documentation": "gpt-6.2-sol"})
        self.assertEqual(state["model_updates"], {"main": "cheaper"})
        audit.assert_called_once()
        settings = {role["role"]: role for role in model_settings.settings()["roles"]}
        self.assertEqual(settings["main"]["auto_update"], "cheaper")
        self.assertEqual(settings["light"]["auto_update"], "off")
        self.assertEqual(settings["documentation"]["model_class"], "sol")
        before = copy.deepcopy(state)
        with patch.dict(sys.modules, {"admin_console": types.SimpleNamespace(audit=audit)}):
            for data in ({"updates": {"main": "sometimes"}}, {"updates": []}, {"updates": {"other": "always"}}):
                with self.assertRaises(ValueError):
                    model_settings.set_models(data, 12)
        self.assertEqual(state, before)

    def test_refresh_persists_upgrade_and_audits_it_but_does_not_advance_on_lookup_failure(self):
        models = [self.model("gpt-5.6-sol", input=4, cached_input=0.4, output=20), self.model("gpt-6.2-sol", description="Programming and workflow automation.",
                                                                                description_source="https://developers.openai.com/models")]
        state, cursor = self.database({"models": {"main": "gpt-5.6-sol"}, "model_updates": {"main": "cheaper"}})
        client, audit = MagicMock(), Mock()
        client.models.list.return_value.data = [types.SimpleNamespace(id=item["id"]) for item in models]
        client.responses.create.return_value.output_text = json.dumps({"models": {item["id"]: item for item in models}})
        with patch.dict(sys.modules, {"openai": types.SimpleNamespace(OpenAI=Mock(return_value=client)),
                                      "admin_console": types.SimpleNamespace(audit=audit)}), \
                patch.object(model_settings, "model_for", return_value="gpt-5.6-sol"), \
                patch.object(model_settings, "_fetch_official_descriptions", return_value={}):
            model_settings.refresh_catalog("test-key", force=True)
            self.assertEqual(state["models"]["main"], "gpt-6.2-sol")
            self.assertEqual(audit.call_args.args[1:4], (None, "auto_update_model", "main"))
            self.assertEqual(model_settings.settings()["descriptions"]["gpt-6.2-sol"], "Programming and workflow automation.")
            state["models"] = {"main": "gpt-5.6-sol"}
            client.responses.create.side_effect = RuntimeError("lookup unavailable")
            catalog = model_settings.refresh_catalog("test-key", force=True)
            self.assertTrue(catalog["price_error"])
            self.assertEqual(state["models"]["main"], "gpt-5.6-sol")
            self.assertEqual(audit.call_count, 1)

    def test_descriptions_refresh_even_when_llm_pricing_lookup_fails(self):
        models = [self.model("gpt-6-luna"), self.model("gpt-6-sol")]
        state, _ = self.database({"models": {"main": "gpt-5.6-sol"}})
        client, audit = MagicMock(), Mock()
        client.models.list.return_value.data = [types.SimpleNamespace(id=item["id"]) for item in models]
        client.responses.create.side_effect = RuntimeError("lookup unavailable")
        descriptions = {name: {"description": desc, "description_source": model_settings.MODEL_CATALOG_URL}
                        for name, desc in [("gpt-6-luna", "Focused tasks."), ("gpt-6-sol", "Coding workflows."),
                                           ("gpt-5.6-sol", "Previous general model.")]}
        with patch.dict(sys.modules, {"openai": types.SimpleNamespace(OpenAI=Mock(return_value=client)),
                                      "admin_console": types.SimpleNamespace(audit=audit)}), \
                patch.object(model_settings, "model_for", return_value="gpt-5.6-sol"), \
                patch.object(model_settings, "_fetch_official_descriptions", return_value=descriptions) as fetch:
            catalog = model_settings.refresh_catalog("test-key", force=True)
            self.assertTrue(catalog["price_error"])
            self.assertIsNone(catalog["description_error"])
            self.assertEqual(model_settings.settings()["descriptions"]["gpt-6-luna"], "Focused tasks.")
            self.assertEqual(model_settings.settings()["descriptions"]["gpt-5.6-sol"], "Previous general model.")
            fetch.side_effect = OSError("network unavailable")
            catalog = model_settings.refresh_catalog("test-key", force=True)
            self.assertTrue(catalog["description_error"])
            self.assertEqual(model_settings.settings()["descriptions"]["gpt-6-luna"], "Focused tasks.")
            audit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
