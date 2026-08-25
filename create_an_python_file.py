#!/usr/bin/env python3
"""
 * [ST-609] Create an python file
 * Requirement: create an code to add 2 numbers from a user
 */

def add_numbers(a: float, b: float) -> float:
    """Return the arithmetic sum of two numbers."""
    return a + b

def get_user_input(prompt: str) -> float:
    """Prompt user for a valid numeric value with validation."""
    while True:
        try:
            val = input(prompt).strip()
            return float(val)
        except ValueError:
            print("Error: Invalid number format. Please enter a valid number.")

def main() -> None:
    print("=== Addition Program ===")
    num1 = get_user_input("Enter the first number: ")
    num2 = get_user_input("Enter the second number: ")
    result = add_numbers(num1, num2)
    if result.is_integer():
        print(f"Result: {int(result)}")
    else:
        print(f"Result: {result}")

if __name__ == "__main__":
    main()