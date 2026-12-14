"""Tests for the Calculator tool (agents/tools/calculator.py)."""

from app.agents.tools.calculator import calculate


class TestCalculatorBasicArithmetic:
    def test_addition(self):
        assert calculate("2 + 3") == "5"

    def test_subtraction(self):
        assert calculate("10 - 4") == "6"

    def test_multiplication(self):
        assert calculate("6 * 7") == "42"

    def test_division(self):
        assert calculate("10 / 4") == "2.5"

    def test_floor_division(self):
        assert calculate("10 // 3") == "3"

    def test_modulo(self):
        assert calculate("10 % 3") == "1"

    def test_power(self):
        assert calculate("2 ** 10") == "1024"

    def test_unary_negation(self):
        assert calculate("-5 + 10") == "5"

    def test_compound_expression(self):
        assert calculate("2 + 3 * 4") == "14"

    def test_parentheses(self):
        assert calculate("(2 + 3) * 4") == "20"


class TestCalculatorFunctions:
    def test_abs(self):
        assert calculate("abs(-42)") == "42"

    def test_round(self):
        assert calculate("round(3.14159, 2)") == "3.14"

    def test_min(self):
        assert calculate("min(5, 3, 8)") == "3"

    def test_max(self):
        assert calculate("max(5, 3, 8)") == "8"

    def test_int_cast(self):
        assert calculate("int(3.9)") == "3"

    def test_float_cast(self):
        assert calculate("float(5)") == "5"


class TestCalculatorSafety:
    def test_division_by_zero(self):
        result = calculate("1 / 0")
        assert result.startswith("Error:")

    def test_disallows_import(self):
        result = calculate("__import__('os')")
        assert result.startswith("Error:")

    def test_disallows_string_literal(self):
        result = calculate("'hello'")
        assert result.startswith("Error:")

    def test_disallows_unknown_function(self):
        result = calculate("eval('1+1')")
        assert result.startswith("Error:")

    def test_empty_expression(self):
        result = calculate("")
        assert result.startswith("Error:")

    def test_exponent_too_large(self):
        result = calculate("2 ** 10001")
        assert result.startswith("Error:")


class TestCalculatorEdgeCases:
    def test_float_result_cleans_trailing_zeros(self):
        result = calculate("10 / 2")
        assert result == "5"

    def test_large_number(self):
        result = calculate("999 * 999")
        assert result == "998001"

    def test_whitespace_in_expression(self):
        result = calculate("  2  +  2  ")
        assert result == "4"
