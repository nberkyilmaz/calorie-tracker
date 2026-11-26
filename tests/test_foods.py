import unittest

import tests  # noqa: F401  (puts src/ on the path)

from calories.foods import Food, head_word, match_food, parse_estimate, parse_label_row


def label(name, calories, notes=""):
    return parse_label_row(1, name, calories, notes, f"{name} | {calories} | {notes}")


class LabelTest(unittest.TestCase):
    def test_per_grams(self):
        food = label("Walnuts", "370 per 50 g", "35 g fat, 7 g protein")
        self.assertEqual((food.kcal_low, food.amount, food.unit, food.amount_grams), (370, 50, "g", 50))
        self.assertEqual((food.protein_g, food.fat_g), (7, 35))
        self.assertAlmostEqual(food.expected_kcal(grams=10)[0], 74)

    def test_per_bar(self):
        food = label("Reese's protein bar", "240 per bar", "18 g protein")
        self.assertEqual((food.unit, food.amount, food.piece_kcal_low), ("piece", 1, 240))

    def test_pieces_with_grams(self):
        food = label("Pista biscuit", "390 per 3 pieces (72 g)")
        self.assertEqual((food.piece_kcal_low, food.amount_grams), (130, 72))
        self.assertAlmostEqual(food.expected_kcal(grams=24)[0], 130)

    def test_grams_with_pieces(self):
        food = label("Dark chocolate", "200 per 40 g (10 squares)")
        self.assertEqual(food.piece_kcal_low, 20)

    def test_a_pack(self):
        food = label("Smoked salmon", "140 per 75 g pack", "18 g protein, salty")
        self.assertEqual((food.amount_grams, food.pieces, food.piece_kcal_low), (75, 1, 140))
        self.assertTrue(food.salty)

    def test_the_owner_figure_for_one_piece_wins(self):
        food = label("Fresh sukkary dates", "130 per 40 g", "About 12.5 g each, so about 40 per date.")
        self.assertEqual(food.piece_kcal_low, 40)

    def test_millilitres(self):
        food = label("Almond milk", "35 per 250 ml")
        self.assertEqual(food.expected_kcal(ml_low=500, ml_high=600), (70, 84))


class EstimateTest(unittest.TestCase):
    def test_per_100_g_with_protein(self):
        food = parse_estimate(1, "Boiled chicken breast: 165 kcal and 30 g protein per 100 g")
        self.assertEqual((food.kcal_low, food.amount_grams, food.protein_g), (165, 100, 30))

    def test_a_range_per_100_g(self):
        food = parse_estimate(1, "Sea bass, baked: 125 to 160 per 100 g (200 used as a ceiling)")
        self.assertEqual((food.kcal_low, food.kcal_high), (125, 160))
        self.assertEqual(food.name, "Sea bass, baked")

    def test_each_and_per_100_g(self):
        food = parse_estimate(1, "Egg, cooked without oil: about 70 to 75 each (about 155 per 100 g cooked)")
        self.assertEqual((food.piece_kcal_low, food.piece_kcal_high, food.kcal_low), (70, 75, 155))

    def test_a_bare_number_is_one_piece(self):
        food = parse_estimate(1, "Kabob House chicken kofta skewer: about 250 to 300")
        self.assertEqual((food.piece_kcal_low, food.piece_kcal_high), (250, 300))

    def test_text_it_cannot_read_is_kept(self):
        food = parse_estimate(1, "Chicken wing piece (drumette or flat): 100 with skin, 55 skinless")
        self.assertIsNone(food.kcal_low)
        self.assertIsNone(food.piece_kcal_low)
        self.assertEqual(food.notes, "100 with skin, 55 skinless")


class MatchTest(unittest.TestCase):
    foods = [
        Food(1, "Ocean's albacore flaked white tuna", "label", ""),
        Food(2, "Milk chocolate covered almonds", "label", ""),
        Food(3, "Sushi tray", "label", ""),
        Food(4, "Skinless chicken thigh meat", "estimate", ""),
        Food(5, "Silk unsweetened almond milk", "label", ""),
        Food(6, "Chicken shawarma wrap", "estimate", ""),
        Food(7, "Dark chocolate", "label", ""),
        Food(8, "Kabob House chicken kofta skewer", "estimate", ""),
    ]

    def name_of(self, text):
        food = match_food(text.split(",")[0], text, self.foods)
        return food.name if food else None

    def test_a_short_name_for_a_long_one(self):
        self.assertEqual(self.name_of("Albacore tuna, 1 can"), "Ocean's albacore flaked white tuna")
        self.assertEqual(self.name_of("Sushi, 116 g"), "Sushi tray")
        self.assertEqual(self.name_of("Chicken thighs, 3"), "Skinless chicken thigh meat")

    def test_a_longer_name_for_a_short_one(self):
        self.assertEqual(self.name_of("Shawarma House (Uptown) chicken wrap, half"), "Chicken shawarma wrap")

    def test_the_head_word_must_be_there(self):
        self.assertIsNone(self.name_of("Milk chocolate, 26 g"))
        self.assertEqual(self.name_of("Milk chocolate covered almonds, 4 pieces"), "Milk chocolate covered almonds")
        self.assertEqual(self.name_of("Kabob House (Downtown) chicken kofta kabob, 2 skewers"), "Kabob House chicken kofta skewer")

    def test_almond_milk_is_not_almonds(self):
        self.assertEqual(self.name_of("Unsweetened almond milk, 250 ml"), "Silk unsweetened almond milk")

    def test_one_vague_word_matches_nothing(self):
        self.assertIsNone(self.name_of("Chicken, 100 g"))
        self.assertIsNone(self.name_of("Banana, 205 g"))

    def test_head_word(self):
        self.assertEqual(head_word("Milk chocolate covered almonds"), "almond")
        self.assertEqual(head_word("Sushi tray"), "sushi")
        self.assertEqual(head_word("Egg, cooked without oil"), "egg")


if __name__ == "__main__":
    unittest.main()
