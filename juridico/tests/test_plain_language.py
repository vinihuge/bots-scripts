"""Offline, synthetic-only contract checks for explicar-juridiques."""
import re
import unittest
from pathlib import Path


SKILL = Path(__file__).resolve().parents[2] / "skills/juridico/explicar-juridiques/SKILL.md"


class PlainLanguageSkillTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = SKILL.read_text(encoding="utf-8")
        cls.body = cls.text.split("\n---\n", 1)[1]

    def test_metadata_and_independent_credit(self):
        self.assertTrue(self.text.startswith("---\n"))
        self.assertRegex(self.text, r"(?m)^name: explicar-juridiques$")
        self.assertRegex(self.text, r"(?m)^description: Use when explicar juridiquês")
        self.assertIn("dougdevitre/legal-plain-language", self.body)
        self.assertIn("MIT", self.body)
        self.assertIn("independentemente", self.body)

    def test_privacy_and_local_delivery(self):
        for term in ("profile `juridico`", "inferência **local confirmada**", "modelo for remoto",
                     "antes de abrir PDF", "Nenhum serviço externo", "Markdown", "pasta local do próprio processo",
                     "stdout", "apenas o caminho absoluto", "nunca envie a explicação a Zeus"):
            with self.subTest(term=term):
                self.assertIn(term, self.body)
        self.assertNotIn("OPENAI_KEY", self.text)

    def test_synthetic_semantic_traps_are_covered(self):
        # Example, not an actual case: "A ré poderá depositar R$ 120,00 em até
        # 5 dias após a intimação, salvo se não receber a guia." Each trap
        # must be addressed by the procedure without executing an LLM.
        for source_feature, required in (
            ("A ré", "sujeito e destinatário"),
            ("poderá", "`poderá` = possibilidade/faculdade"),
            ("R$ 120,00", "números/valores"),
            ("5 dias", "unidades"),
            ("após a intimação", "gatilhos temporais"),
            ("salvo se", "condições"),
            ("não receber", "negações e exceções"),
        ):
            with self.subTest(source_feature=source_feature):
                self.assertIn(required, self.body)
        self.assertIn("`deverá` = obrigação", self.body)
        self.assertIn("data da intimação válida não é inferível", self.body)

    def test_synthetic_optional_response_stays_linguistic(self):
        # Regression fixture is fictional; assertions check the skill contract,
        # not the nondeterministic behavior of a live model.
        passage = ("Se a parte receber a notificação, poderá apresentar resposta "
                   "em cinco dias, contados do recebimento.")
        self.assertIn(passage, self.body)
        for fragment in ("o trecho isolado não impõe obrigação de praticar a ação",
                         "não acrescente que a parte pode deixar de responder, ficar inerte",
                         "não haverá consequência", "este trecho isolado não impõe obrigação de responder"):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, self.body)
        for forbidden_paraphrase in ("pode não responder", "pode ficar inerte", "não sofre consequência",
                                     "existe um prazo de cinco dias a partir do recebimento"):
            with self.subTest(forbidden_paraphrase=forbidden_paraphrase):
                self.assertRegex(self.body, rf"Não reescreva como [^\n]*`{forbidden_paraphrase}`")

    def test_synthetic_receipt_is_source_wording_not_deadline(self):
        self.assertIn("`contados do recebimento` como **redação do trecho**", self.body)
        self.assertIn("sem paráfrase `os cinco dias são contados a partir do momento em que a notificação é recebida`", self.body)
        self.assertIn("nem conclusão de que o prazo legal começa no recebimento", self.body)
        self.assertIn("não é possível determinar a contagem legal nem o vencimento efetivo", self.body)
        self.assertIn("Não diga que há `previsão legal ou processual` sem fonte normativa", self.body)
        self.assertIn("Não invente uma obrigação de receber a notificação", self.body)
        self.assertIn("nem infira data inicial, data final, contagem ou vencimento efetivo", self.body)
        self.assertRegex(self.body, r"Não reescreva como [^\n]*`o prazo começa a correr após o recebimento`")
        self.assertRegex(self.body, r"Não reescreva como [^\n]*`o último dia é \.\.\.`")

    def test_attribution_citations_and_uncertainty(self):
        for term in ("página física", "arquivo.pdf, p. N (peça/ato ...)",
                     "Alegação não vira fato comprovado", "pedido não vira decisão",
                     "[opinião]", "[ambiguidade]", "fonte não verificada",
                     "não é possível concluir só com ele", "Não inclua recomendação"):
            with self.subTest(term=term):
                self.assertIn(term, self.body)
        self.assertRegex(self.body, re.compile(r"Não use para aconselhar.*providências", re.I))


if __name__ == "__main__":
    unittest.main()
