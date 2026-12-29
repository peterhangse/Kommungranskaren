"""Prov av appen utan webbläsare, utan nät och utan riktig AI.

Kör: python -m unittest discover tests
"""
import io
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as Ns
from unittest import mock

import pandas as pd
import streamlit as st
from streamlit.testing.v1 import AppTest

ROT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROT))

from modules import exporter  # noqa: E402
from modules.claude_coach import GranskningsCoach  # noqa: E402

RADER = pd.DataFrame({
    "Datum": ["2023-01-15", "2023-01-20", "2023-02-03"],
    "Belopp": [15000, 4500, 99000],
    "Konto": [5810, 6071, 6550],
    "Kontonamn": ["Bilhyra", "Representation", "Konsulter"],
    "Leverantör": ["Hertz", "Fina Fisken", "Hertz"],
    "Beskrivning": ["Hyrbil", "Lunch", "Rådgivning"],
})


class Uppladdad(io.BytesIO):
    """Som Streamlits uppladdade fil: ett namn och ett innehåll."""

    def __init__(self, namn, innehall):
        super().__init__(innehall)
        self.name = namn


def excelfil(tabeller):
    ut = io.BytesIO()
    with pd.ExcelWriter(ut, engine="xlsxwriter") as skrivare:
        for ark, tabell in tabeller.items():
            tabell.to_excel(skrivare, sheet_name=ark, index=False)
    return Uppladdad("huvudbok.xlsx", ut.getvalue())


class AppProv(unittest.TestCase):
    def setUp(self):
        self.fil = excelfil({"Blad1": RADER})
        for lapp in (
            mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "prov"}),
            mock.patch.object(st, "file_uploader", lambda *a, **k: self.fil),
        ):
            lapp.start()
            self.addCleanup(lapp.stop)
        self.app = AppTest.from_file(str(ROT / "app.py"), default_timeout=60).run()

    def ga_till(self, sida):
        self.app.sidebar.radio[0].set_value(sida).run()
        self.assertFalse(self.app.exception)

    def klicka(self, text):
        next(k for k in self.app.button if k.label.startswith(text)).click().run()
        self.assertFalse(self.app.exception)

    def importera(self):
        self.ga_till("Import")
        self.klicka("Rensa och importera")

    def all_text(self):
        return "\n".join(str(x.value) for x in [*self.app.markdown, *self.app.text_area])

    # Import

    def test_filen_lases_en_gang_fast_man_klickar_flera_ganger(self):
        with mock.patch.object(pd.ExcelFile, "parse", autospec=True, side_effect=pd.ExcelFile.parse) as las:
            self.ga_till("Import")
            self.app.selectbox[5].set_value("Kontonamn").run()
            self.app.selectbox[5].set_value("Beskrivning").run()
            self.assertEqual(las.call_count, 1)

            self.fil = excelfil({"Blad1": RADER.head(2)})
            self.app.run()
            self.assertEqual(las.call_count, 2)
            self.assertIn("2 rader", self.app.success[0].value)

    def test_byte_av_ark_visar_det_nya_arket(self):
        self.fil = excelfil({"Ett": RADER, "Två": RADER.head(1)})
        self.ga_till("Import")
        self.assertIn("3 rader", self.app.success[0].value)
        self.app.selectbox[0].set_value("Två").run()
        self.assertIn("1 rader", self.app.success[0].value)

    def test_flera_huvudboksark_laggs_ihop(self):
        self.fil = excelfil({"Huvudbok jan": RADER, "Huvudbok feb": RADER.head(1), "Info": RADER})
        self.ga_till("Import")
        self.assertIn("4 rader", self.app.success[1].value)

    def test_csv_och_demodata(self):
        self.fil = Uppladdad("bok.csv", RADER.to_csv(index=False, sep=";").encode("latin-1"))
        self.ga_till("Import")
        self.assertIn("3 rader och 6 kolumner", self.app.success[0].value)
        self.fil = None
        self.klicka("Ladda demo-data")
        self.assertIn("20 rader", self.app.success[0].value)

    def test_sidofaltet_visar_importen_direkt(self):
        self.importera()
        self.assertIn("3 transaktioner", self.app.sidebar.success[0].value)

    def test_ny_import_tar_bort_flaggor_fran_forra_filen(self):
        self.importera()
        self.ga_till("Analys")
        self.klicka("Kör automatisk analys")
        self.assertTrue(self.app.session_state.flags)
        self.importera()
        self.assertEqual(self.app.session_state.flags, [])
        self.assertEqual(self.app.session_state.summary, {})

    # Export

    def test_exportfilerna_byggs_en_gang_per_import(self):
        self.importera()
        self.ga_till("Analys")
        self.klicka("Kör automatisk analys")
        with mock.patch.object(exporter, "export_to_excel", side_effect=exporter.export_to_excel) as bygg:
            self.ga_till("Export")
            self.app.text_input[0].set_value("Annat AB").run()
            self.assertEqual(bygg.call_count, 1)
            self.fil = excelfil({"Blad1": RADER.head(2)})
            self.importera()
            self.ga_till("Export")
            self.assertEqual(bygg.call_count, 2)
            self.assertEqual(len(bygg.call_args.args[0]), 2)

    # AI-svaren

    def test_klick_pa_vanlig_leverantor_gar_att_soka(self):
        self.importera()
        self.ga_till("Korsreferens")
        with mock.patch.object(GranskningsCoach, "research_supplier", return_value="Svar om Hertz") as sok:
            self.klicka("Hertz (2)")
            self.klicka("Sök leverantör")
            sok.assert_called_once_with("Hertz")
        self.app.number_input[0].set_value(1).run()
        self.assertIn("Svar om Hertz", self.all_text())

    def test_analysen_av_en_transaktion_ligger_kvar_for_samma_rad(self):
        self.importera()
        self.ga_till("Korsreferens")
        with mock.patch.object(GranskningsCoach, "analyze_transaction", return_value="Risknivå 2"):
            self.klicka("Analysera denna transaktion")
        self.app.text_input[0].set_value("Hertz").run()
        self.assertIn("Risknivå 2", self.all_text())
        self.app.number_input[0].set_value(1).run()
        self.assertNotIn("Risknivå 2", self.all_text())

    def test_brevet_ligger_kvar_efter_nasta_klick(self):
        self.ga_till("Begäran")
        with mock.patch.object(GranskningsCoach, "generate_request_letter", return_value="Hej registrator"):
            self.klicka("Generera begäran")
        self.app.text_input[1].set_value("2022-01-01").run()
        self.assertIn("Hej registrator", self.all_text())


class CoachProv(unittest.TestCase):
    def setUp(self):
        lapp = mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "prov"})
        lapp.start()
        self.addCleanup(lapp.stop)

    def coach(self, *svar):
        coach = GranskningsCoach()
        self.skickat = []

        def create(**fraga):
            self.skickat.append(fraga)
            return svar[len(self.skickat) - 1]

        coach.client = Ns(messages=Ns(create=create))
        return coach

    @staticmethod
    def svar(*block, stop="end_turn", container=None):
        return Ns(content=list(block), stop_reason=stop, container=container)

    def test_svarstexten_hittas_aven_nar_modellen_tanker_forst(self):
        coach = self.coach(self.svar(Ns(type="thinking", thinking=""), Ns(type="text", text="Konto 6071 är")))
        self.assertEqual(coach.ask("Vad är 6071?"), "Konto 6071 är")
        self.assertNotIn("claude-sonnet-4-2025", self.skickat[0]["model"])
        self.assertGreaterEqual(self.skickat[0]["max_tokens"], 16000)

    def test_pausad_webbsokning_fortsatter(self):
        paus = self.svar(Ns(type="server_tool_use"), stop="pause_turn", container=Ns(id="c1"))
        coach = self.coach(paus, self.svar(Ns(type="text", text="ABC AB "), Ns(type="text", text="ägs av X.")))
        self.assertEqual(coach.research_supplier("ABC AB"), "ABC AB ägs av X.")
        self.assertEqual(self.skickat[1]["messages"][-1], {"role": "assistant", "content": paus.content})
        self.assertEqual(self.skickat[1]["container"], "c1")

    def test_nekat_och_avklippt_svar_sags_i_klartext(self):
        self.assertIn("avböjde", self.coach(self.svar(stop="refusal")).ask("?"))
        klippt = self.coach(self.svar(Ns(type="text", text="Början"), stop="max_tokens")).ask("?")
        self.assertIn("Början", klippt)
        self.assertIn("avklippt", klippt)

    def test_utan_nyckel_blir_det_ett_meddelande_inte_en_krasch(self):
        del os.environ["ANTHROPIC_API_KEY"]
        self.assertIn("ANTHROPIC_API_KEY", GranskningsCoach().ask("Hej"))


if __name__ == "__main__":
    unittest.main()
