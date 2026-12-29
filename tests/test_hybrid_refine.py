import json
import unittest
from app.hybrid_refine import refine_hypotheses, refine_with_glossary


class RefineTests(unittest.TestCase):
    def kind(self, result, name):
        return any(f.kind == name for f in result.flags)

    def test_identity_no_glossary(self):
        r=refine_hypotheses("Сохранить текст.  Не менять.")
        self.assertEqual(r.output,r.primary_raw)
        self.assertEqual(r.selected_source,"primary")
        self.assertFalse(r.review_required)

    def test_exact_name(self):
        r=refine_hypotheses("ивонов выступил.", replacements={"ивонов":"Иванов"})
        self.assertEqual(r.output,"Иванов выступил.")
        self.assertEqual(r.edits[0].original, "ивонов")
        self.assertEqual(r.primary_raw,"ивонов выступил.")
        self.assertEqual((r.edits[0].start,r.edits[0].end),(0,6))
        self.assertEqual(r.selected_source,"primary_explicit_glossary")

    def test_abbreviation_case_target(self):
        self.assertEqual(refine_hypotheses("В CRM",replacements={"crm":"CRM"}).output,"В CRM")
        self.assertEqual(refine_hypotheses("решение си эр эм",replacements={"си эр эм":"CRM"}).output,"решение CRM")

    def test_no_fuzzy(self):
        r=refine_hypotheses("Сафронов",known_terms=["Сафонов"])
        self.assertEqual(r.output,"Сафронов")
        self.assertFalse(r.flags)

    def test_case_and_horizontal_whitespace(self):
        r=refine_hypotheses("СИ\tЭР  ЭМ, готово",replacements={"си эр эм":"CRM"})
        self.assertEqual(r.output,"CRM, готово")

    def test_no_cross_line_or_partial_identifiers(self):
        r=refine_hypotheses("си\nэр эм; Алиса; супер-си эр эм; си эр эм2",replacements={"си эр эм":"CRM","лис":"Лис"})
        self.assertEqual(r.output,r.primary_raw)
        self.assertFalse(r.edits)

    def test_no_cascade(self):
        r=refine_hypotheses("абв",replacements={"абв":"бвг","бвг":"вгд"})
        self.assertEqual(r.output,"бвг")
        self.assertEqual(len(r.edits),1)

    def test_longest_match(self):
        r=refine_hypotheses("проект омега стандарт",replacements={"омега":"Альфа","омега стандарт":"Omega Standard"})
        self.assertEqual(r.output,"проект Omega Standard")
        self.assertEqual(len(r.edits),1)

    def test_cross_overlap(self):
        r=refine_hypotheses("абв бвг вгд",replacements={"абв бвг":"Альфа","бвг вгд":"Бета"})
        self.assertEqual(r.output,r.primary_raw)
        self.assertTrue(self.kind(r,"glossary_overlap"))

    def test_duplicate_conflicting_rule(self):
        r=refine_hypotheses("тест",replacements={"тест":"Тест-А","ТЕСТ":"Тест-Б"})
        self.assertEqual(r.output,r.primary_raw)
        self.assertTrue(self.kind(r,"ambiguous_glossary_rule"))

    def test_empty_and_control_rules(self):
        r=refine_hypotheses("тест",replacements={"":"Вставка","тест":"x\nвиртуальное решение"})
        self.assertEqual(r.output,r.primary_raw)
        self.assertTrue(self.kind(r,"invalid_glossary_rule"))

    def test_protect_number(self):
        r=refine_hypotheses("бюджет 25 000 рублей",replacements={"25 000":"50 000"})
        self.assertEqual(r.output,r.primary_raw)
        self.assertTrue(self.kind(r,"sensitive_glossary_rule"))

    def test_protect_number_words(self):
        r=refine_hypotheses("двадцать пять",replacements={"двадцать пять":"сорок пять"})
        self.assertEqual(r.output,r.primary_raw)
        self.assertTrue(self.kind(r,"sensitive_glossary_rule"))

    def test_protect_date_and_unit(self):
        r=refine_hypotheses("май и 15 рублей",replacements={"май":"июнь","рублей":"долларов"})
        self.assertEqual(r.output,r.primary_raw)
        self.assertEqual(sum(f.kind=="sensitive_glossary_rule" for f in r.flags),2)

    def test_protect_negation(self):
        r=refine_hypotheses("не принимаем",replacements={"не принимаем":"принимаем"})
        self.assertEqual(r.output,r.primary_raw)
        self.assertTrue(self.kind(r,"sensitive_glossary_rule"))

    def test_name_and_number_preserved(self):
        r=refine_hypotheses("не Ивонов 25",replacements={"не ивонов 25":"не Иванов 25"})
        self.assertEqual(r.output,"не Иванов 25")
        self.assertFalse(r.review_required)

    def test_same_id_digit_can_be_preserved(self):
        r=refine_hypotheses("1эс",replacements={"1эс":"1С"})
        self.assertEqual(r.output,"1С")
        self.assertFalse(r.review_required)

    def test_unaligned_draft_no_conflict(self):
        r=refine_hypotheses("решение не принято до 25 мая","решение")
        self.assertEqual(r.alternative_state,"unaligned")
        self.assertIsNone(r.lexical_difference)
        self.assertFalse(r.flags)
        self.assertEqual(r.output,r.primary_raw)

    def test_misaligned_flag_string_not_truthy(self):
        r=refine_hypotheses("25","50",alternative_is_aligned="yes")
        self.assertEqual(r.alternative_state,"unaligned")
        self.assertFalse(r.flags)

    def test_aligned_amount_conflict_retains_primary(self):
        r=refine_hypotheses("бюджет 25 тысяч","бюджет 30 тысяч",alternative_is_aligned=True)
        self.assertTrue(self.kind(r,"number_date_unit_disagreement"))
        self.assertEqual(r.output,"бюджет 25 тысяч")
        self.assertEqual(r.alternative_raw,"бюджет 30 тысяч")
        self.assertTrue(r.lexical_difference)

    def test_aligned_signed_amount(self):
        r=refine_hypotheses("остаток -25%","остаток 25%",alternative_is_aligned=True)
        self.assertTrue(self.kind(r,"number_date_unit_disagreement"))

    def test_aligned_currency_conflict(self):
        r=refine_hypotheses("бюджет 25 ₽","бюджет 25 €",alternative_is_aligned=True)
        self.assertTrue(self.kind(r,"number_date_unit_disagreement"))

    def test_aligned_deadline_conflict(self):
        r=refine_hypotheses("до вторника","до четверга",alternative_is_aligned=True)
        self.assertTrue(self.kind(r,"number_date_unit_disagreement"))

    def test_aligned_negation_scope(self):
        r=refine_hypotheses("не утверждаем бюджет","утверждаем не бюджет",alternative_is_aligned=True)
        self.assertTrue(self.kind(r,"negation_disagreement"))
        self.assertEqual(r.output,r.primary_raw)

    def test_aligned_term_conflict(self):
        r=refine_hypotheses("Иванов отвечает","Петров отвечает",known_terms=["Иванов","Петров"],alternative_is_aligned=True)
        self.assertTrue(self.kind(r,"known_term_disagreement"))
        self.assertEqual(r.output,r.primary_raw)

    def test_aligned_acronym_conflict(self):
        r=refine_hypotheses("новая CRM","новая СРМ",alternative_is_aligned=True)
        self.assertTrue(self.kind(r,"abbreviation_disagreement"))

    def test_aligned_case_only_acronym_not_conflict(self):
        r=refine_hypotheses("новая CRM.","Новая crm!",alternative_is_aligned=True)
        self.assertFalse(r.flags)
        self.assertFalse(r.lexical_difference)

    def test_explicit_alias_resolves_aligned_lexical_difference(self):
        r=refine_hypotheses("в си эр эм","в CRM",replacements={"си эр эм":"CRM"},alternative_is_aligned=True)
        self.assertEqual(r.output,"в CRM")
        self.assertEqual(r.primary_raw,"в си эр эм")
        self.assertFalse(r.flags)
        self.assertFalse(r.lexical_difference)

    def test_plain_disagreement_no_autoswap(self):
        r=refine_hypotheses("обсудили инициативу","проверили отчёт",alternative_is_aligned=True)
        self.assertTrue(r.lexical_difference)
        self.assertEqual(r.output,r.primary_raw)
        self.assertFalse(r.flags)

    def test_aligned_empty(self):
        r=refine_hypotheses("результат","",alternative_is_aligned=True)
        self.assertTrue(self.kind(r,"alternative_empty"))
        self.assertEqual(r.output,"результат")
        self.assertIsNone(r.lexical_difference)

    def test_primary_empty_never_replace(self):
        r=refine_hypotheses("","25 рублей",alternative_is_aligned=True)
        self.assertTrue(self.kind(r,"primary_empty"))
        self.assertEqual(r.output,"")

    def test_bridge_never_invokes_fuzzy_apply(self):
        class G:
            replacements={"ивонов":"Иванов"}
            terms=["Иванов"]
            def apply(self, text):
                raise AssertionError("Fuzzy must not execute")
        r=refine_with_glossary("ивонов",glossary=G())
        self.assertEqual(r.output,"Иванов")
        self.assertTrue(json.loads(json.dumps(r.as_dict(),ensure_ascii=False))["edits"])

    def test_safe_distinct_edits_keep_original_offsets(self):
        r=refine_hypotheses("ивонов и си эр эм.",replacements={"ивонов":"Иванов","си эр эм":"CRM"})
        self.assertEqual(r.output,"Иванов и CRM.")
        for e in r.edits:
            self.assertEqual(r.primary_raw[e.start:e.end],e.original)

    def test_negative_number_and_glossary_edit_refused(self):
        r=refine_hypotheses("−25",replacements={"−25":"25"})
        self.assertEqual(r.output,"−25")
        self.assertTrue(self.kind(r,"sensitive_glossary_rule"))

    def test_similar_date_formats_remain_review_only(self):
        r=refine_hypotheses("25 мая","двадцать пятого мая",alternative_is_aligned=True)
        self.assertTrue(self.kind(r,"number_date_unit_disagreement"))
        self.assertEqual(r.output,r.primary_raw)

    def test_only_glossary_rule_target_case_changes(self):
        r=refine_hypotheses("интерфейс с эр эм",replacements={"с эр эм":"CRM"})
        self.assertEqual(r.output,"интерфейс CRM")
        self.assertFalse(r.flags)


    def test_identity_long_rule_protects_shorter_alias(self):
        r=refine_hypotheses("омега плюс и омега",replacements={"омега":"Альфа","омега плюс":"омега плюс"})
        self.assertEqual(r.output,"омега плюс и Альфа")
        self.assertEqual(len(r.edits),1)

    def test_explicit_sign_words_are_sensitive(self):
        r=refine_hypotheses("минус 25 процентов",replacements={"минус":"плюс"})
        self.assertEqual(r.output,r.primary_raw)
        self.assertTrue(self.kind(r,"sensitive_glossary_rule"))

    def test_no_partial_number_identifier_edit(self):
        r=refine_hypotheses("бюджет знак25 рублей",replacements={"знак":"-"})
        self.assertEqual(r.output,r.primary_raw)
        self.assertFalse(r.edits)

    def test_global_marker_check_protects_contextual_sign(self):
        r=refine_hypotheses("остаток - 25 рублей",replacements={"-":"+"})
        self.assertEqual(r.output,r.primary_raw)
        self.assertTrue(self.kind(r,"sensitive_glossary_context"))

if __name__=="__main__":
    unittest.main()
