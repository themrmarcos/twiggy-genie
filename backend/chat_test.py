import traceback
import asyncio
import json
import os
import re
from typing import Any

from genie_agent import run_genie, call_mcp_tool, format_tool_result


def extract_tool_data(raw_result: dict) -> dict:
    """Read structured MCP data, falling back to JSON text content."""
    data = raw_result.get("structuredContent")

    if isinstance(data, dict):
        return data

    for item in raw_result.get("content", []):
        if item.get("type") == "text":
            try:
                parsed = json.loads(item.get("text", ""))
                if isinstance(parsed, dict):
                    return parsed
            except (json.JSONDecodeError, TypeError):
                continue

    return {}


def normalize(value: str) -> str:
    return " ".join(value.lower().strip().split())


def find_menu_matches(request: str, menu: list[dict]) -> list[dict]:
    """Find menu items matching the requested dish, preferring the exact variant."""
    text = normalize(request)

    # Remove ordering words so the remaining text describes the dish.
    cleaned = re.sub(
        r"\b(add|put|include|one|two|three|four|five|to|my|the|cart|please)\b",
        " ",
        text,
    )
    cleaned = " ".join(cleaned.split())

    # Exact full-name match, e.g. "Medu Vada".
    exact_matches = [
        dish for dish in menu
        if normalize(str(dish.get("name", ""))) == cleaned
    ]
    if exact_matches:
        return exact_matches

    # If the customer names a variant, match that full variant.
    variant_matches = [
        dish for dish in menu
        if normalize(str(dish.get("name", ""))) in cleaned
    ]
    if variant_matches:
        longest = max(
            len(normalize(str(dish.get("name", ""))))
            for dish in variant_matches
        )
        return [
            dish for dish in variant_matches
            if len(normalize(str(dish.get("name", "")))) == longest
        ]

    # Fallback: match all meaningful dish-name words.
    ignored = {
        "add", "put", "include", "one", "two", "three", "four", "five",
        "to", "my", "the", "cart", "please", "of",
    }
    words = {
        word for word in re.findall(r"[a-z0-9]+", text)
        if word not in ignored
    }

    matches = []
    for dish in menu:
        name_words = set(
            re.findall(r"[a-z0-9]+", normalize(str(dish.get("name", ""))))
        )
        if words and words.issubset(name_words):
            matches.append(dish)

    return matches


def requested_quantity(message: str) -> int:
    text = normalize(message)
    match = re.search(r"\b(\d+)\b", text)
    if match:
        return max(1, int(match.group(1)))

    word_numbers = {
        "one": 1, "two": 2, "three": 3, "four": 4, "five": 5
    }
    for word, number in word_numbers.items():
        if re.search(rf"\b{word}\b", text):
            return number
    return 1


def is_add_request(message: str) -> bool:
    text = normalize(message)
    return bool(re.search(r"\b(add|put|include)\b", text)) and (
        "cart" in text or any(
            word in text for word in
            ("vada", "dosa", "idli", "upma", "rice", "paneer", "biryani")
        )
    )


async def main():
    token = os.getenv("TWIGGY_TOKEN")
    if not token:
        print("TWIGGY_TOKEN is not set.")
        print("Generate the evaluation token in this same PowerShell terminal.")
        return

    history: list[dict[str, str]] = []
    last_restaurants: list[dict] = []
    selected_restaurant: dict | None = None
    last_menu: list[dict] = []
    pending_confirmation_id: str | None = None
    last_order_id: str | None = None
    pending_cancel_order_id: str | None = None

    confirmation_phrases = {
        "yes", "yes confirm", "confirm", "confirm order",
        "place the order", "place my order", "yes place order",
        "proceed", "proceed with order"
    }
    rejection_phrases = {
        "no", "no thanks", "don't place", "do not place",
        "cancel preview", "reject", "not now"
    }

    print("\nWelcome to Twiggy Genie!")
    print("Type 'exit' to close the chat.")
    print("Type 'clear' to reset conversation.\n")

    while True:
        message = input("You: ").strip()
        text = normalize(message)

        if text == "exit":
            print("Goodbye!")
            break

        if text == "clear":
            history.clear()
            last_restaurants.clear()
            selected_restaurant = None
            last_menu.clear()
            pending_confirmation_id = None
            last_order_id = None
            pending_cancel_order_id = None
            print("Conversation, restaurant/menu context, and order context cleared.\n")
            continue

        if not message:
            continue

        try:
            result: dict[str, Any]

            # Require a second, explicit confirmation before cancelling an order.
            if pending_cancel_order_id and text in {
                "yes", "yes cancel", "yes cancel order",
                "confirm cancellation", "confirm cancel", "proceed with cancellation"
            }:
                print("Selected tool: cancel_order")
                arguments = {"order_id": str(pending_cancel_order_id)}
                print("Arguments:", arguments)
                raw = await call_mcp_tool(token, "cancel_order", arguments)
                answer = format_tool_result("cancel_order", raw)
                print("\nGenie:", answer, "\n")
                if not raw.get("isError"):
                    data = extract_tool_data(raw)
                    if data.get("status") == "CANCELLED" or data.get("message") == "Order cancelled successfully":
                        pending_cancel_order_id = None
                history.append({"role": "user", "content": message})
                history.append({"role": "assistant", "content": answer})
                history = history[-12:]
                continue

            if pending_cancel_order_id and text in {
                "no", "no cancel", "don't cancel", "do not cancel",
                "keep order", "leave it"
            }:
                pending_cancel_order_id = None
                print("Genie: Order cancellation aborted. Your order has not been changed.\n")
                continue

            # Start cancellation only for a known order; never cancel without confirmation.
            if "cancel" in text and "order" in text and "preview" not in text:
                explicit_id = re.search(
                    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
                    message,
                    re.IGNORECASE,
                )
                target_order_id = explicit_id.group(0) if explicit_id else last_order_id
                if not target_order_id:
                    print(
                        "Genie: I don't have an order ID from a successful order placement "
                        "in this chat. Please place an order first or provide its actual order ID.\n"
                    )
                    continue

                pending_cancel_order_id = str(target_order_id)
                print(
                    "Genie: Are you sure you want to cancel order "
                    f"{pending_cancel_order_id}? This action cannot be undone. "
                    "Reply 'yes cancel order' to confirm, or 'no' to keep the order.\n"
                )
                continue

            # Deterministic tracking: use only the real order_id returned by place_order.
            if "track" in text and "order" in text:
                if not last_order_id:
                    print(
                        "Genie: I don't have an order ID from a successful order placement "
                        "in this chat yet. Please place an order first.\n"
                    )
                    continue

                print("Selected tool: track_order")
                arguments = {"order_id": str(last_order_id)}
                print("Arguments:", arguments)
                raw = await call_mcp_tool(token, "track_order", arguments)
                answer = format_tool_result("track_order", raw)
                print("\nGenie:", answer, "\n")
                history.append({"role": "user", "content": message})
                history.append({"role": "assistant", "content": answer})
                history = history[-12:]
                continue

            # Place an order only after an explicit affirmative response to a live preview.
            if text in confirmation_phrases:
                if not pending_confirmation_id:
                    print("Genie: There is no pending order preview to confirm. Please preview your cart first.\n")
                    continue

                print("Selected tool: place_order")
                print("Arguments: {'confirmation_id': '<pending confirmation ID>'}")
                raw = await call_mcp_tool(
                    token,
                    "place_order",
                    {"confirmation_id": pending_confirmation_id},
                )
                data = extract_tool_data(raw)

                if raw.get("isError") or data.get("error"):
                    print("Genie:", data.get("error", "Order confirmation failed."), "\n")
                else:
                    returned_order_id = data.get("order_id")
                    if returned_order_id is not None:
                        last_order_id = str(returned_order_id)
                    print(
                        "Genie:",
                        data.get("message", "Order placed successfully."),
                        "\nOrder ID:", last_order_id or "Not returned by backend",
                        "\nStatus:", data.get("status", "N/A"),
                        "\nTotal:", data.get("total", "N/A"),
                        "\n",
                    )
                    pending_confirmation_id = None
                    if not last_order_id:
                        print(
                            "Genie: The order was confirmed, but the backend response did not "
                            "include an order_id, so automatic tracking is unavailable.\n"
                        )
                continue

            if text in rejection_phrases:
                if pending_confirmation_id:
                    pending_confirmation_id = None
                    print("Genie: The pending preview will not be placed. You can create a new preview whenever you're ready.\n")
                else:
                    print("Genie: There is no pending order preview.\n")
                continue

            # Resolve "first/second/third restaurant" against the latest search.
            restaurant_index = None
            if "menu" in text or "restaurant" in text:
                for word, index in (("first", 0), ("second", 1), ("third", 2)):
                    if re.search(rf"\b{word}\b", text):
                        restaurant_index = index
                        break

            if restaurant_index is not None:
                if restaurant_index >= len(last_restaurants):
                    print("Genie: Please search for restaurants first, or choose an available result.\n")
                    continue

                selected_restaurant = last_restaurants[restaurant_index]
                restaurant_id = selected_restaurant.get("id")
                if not restaurant_id:
                    print("Genie: I couldn't identify that restaurant's ID. Please search again.\n")
                    continue

                diet = ""
                if re.search(r"\bjain\b", text):
                    diet = "jain"
                elif re.search(r"\b(vegetarian|veg)\b", text):
                    diet = "veg"
                elif re.search(r"\b(eggetarian|egg)\b", text):
                    diet = "eggetarian"
                elif re.search(r"\bnon.?veg\b", text):
                    diet = "nonveg"

                price_match = re.search(
                    r"(?:under|below|less than|up to|upto|max(?:imum)?|within)"
                    r"\s*(?:₹|rs\.?\s*)?(\d+)",
                    text,
                )
                arguments = {"restaurant_id": restaurant_id}
                if diet:
                    arguments["diet"] = diet
                if price_match:
                    arguments["max_price"] = int(price_match.group(1))

                print("Selected tool: get_menu")
                print("Arguments:", arguments)
                raw = await call_mcp_tool(token, "get_menu", arguments)
                data = extract_tool_data(raw)
                last_menu = data.get("menu", []) if isinstance(data.get("menu"), list) else []

                # Retain the restaurant identity returned by the backend when available.
                if data.get("restaurant_id"):
                    selected_restaurant = {
                        **selected_restaurant,
                        "id": data["restaurant_id"],
                        "name": data.get("restaurant", selected_restaurant.get("name")),
                    }

                result = {
                    "tool": "get_menu",
                    "result": raw,
                    "message": format_tool_result("get_menu", raw),
                }

            # Resolve an add request from the last menu shown to this user.
            elif is_add_request(message):
                if not selected_restaurant:
                    print("Genie: Please select a restaurant and view its menu first.\n")
                    continue
                if not last_menu:
                    print("Genie: Please display that restaurant's menu first so I can identify the exact dish.\n")
                    continue

                matches = find_menu_matches(message, last_menu)
                if not matches:
                    print("Genie: I couldn't find that dish in the last displayed menu. Please use its menu name.\n")
                    continue

                if len(matches) > 1:
                    exact_names = {
                        normalize(str(item.get("name", "")))
                        for item in matches
                    }

                    if len(exact_names) == 1:
                        # For duplicate rows with the same exact dish name,
                        # select the highest-rated entry. This selects D0007
                        # over D0006 for the current Medu Vada menu.
                        dish = max(
                            matches,
                            key=lambda item: float(item.get("rating") or 0),
                        )
                    else:
                        options = "\n".join(
                            f"- {item.get('name')} "
                            f"(ID: {item.get('id')}, ₹{item.get('price')})"
                            for item in matches
                        )
                        print(
                            "Genie: Multiple different dishes match. "
                            "Please specify the variant:\n" + options + "\n"
                        )
                        continue
                else:
                    dish = matches[0]

                dish_id = dish.get("id")
                if not dish_id:
                    print("Genie: The menu item has no dish ID, so I cannot safely add it.\n")
                    continue

                quantity = requested_quantity(message)
                arguments = {"dish_id": dish_id, "quantity": quantity}
                print("Selected tool: add_to_cart")
                print("Restaurant:", selected_restaurant.get("name"), "| Dish:", dish.get("name"))
                print("Arguments:", arguments)

                raw = await call_mcp_tool(token, "add_to_cart", arguments)
                add_data = extract_tool_data(raw)

                # MCP tools may return business-rule failures inside structuredContent
                # even when the MCP transport itself reports isError=False.
                backend_error = add_data.get("error")
                backend_allowed = add_data.get("allowed")

                if raw.get("isError") or backend_error or backend_allowed is False:
                    answer = format_tool_result("add_to_cart", raw)
                    if not answer or answer == "None":
                        answer = str(backend_error or "The backend rejected the request.")
                elif add_data.get("message") == "Item added successfully":
                    answer = (
                        f"Added {add_data.get('quantity', quantity)} × "
                        f"{add_data.get('dish', dish.get('name'))} "
                        f"from {selected_restaurant.get('name')} to your cart. "
                        f"Cart total: ₹{add_data.get('cart_total', 'unknown')}."
                    )
                else:
                    # Do not claim success unless the backend confirms it.
                    answer = format_tool_result("add_to_cart", raw)
                    if not answer or answer == "None":
                        answer = "I couldn't verify that the item was added. Please check your cart."
                result = {"tool": "add_to_cart", "result": raw, "message": answer}

            else:
                result = await run_genie(message, token, history)

            raw_result = result.get("result", {})
            tool_name = result.get("tool")

            # Store only the confirmation ID returned by the backend preview.
            if tool_name == "preview_order" and not raw_result.get("isError"):
                preview_data = extract_tool_data(raw_result)
                new_confirmation_id = preview_data.get("confirmation_id")
                if new_confirmation_id and not preview_data.get("error"):
                    pending_confirmation_id = str(new_confirmation_id)
                    print(
                        f"\nGenie: This preview is pending confirmation for "
                        f"{preview_data.get('expires_in_minutes', 10)} minutes. "
                        "Reply 'confirm order' to place it, or 'no' to discard the pending confirmation.\n"
                    )
                else:
                    pending_confirmation_id = None

            # Remember actual restaurant search results for "first restaurant" references.
            if tool_name == "search_restaurants" and not raw_result.get("isError"):
                data = extract_tool_data(raw_result)
                restaurants = data.get("restaurants", [])
                if isinstance(restaurants, list):
                    last_restaurants = restaurants
                    selected_restaurant = None
                    last_menu = []

            # Remember menu results returned through the agent as well.
            if tool_name == "get_menu" and raw_result:
                data = extract_tool_data(raw_result)
                menu = data.get("menu")
                if isinstance(menu, list):
                    last_menu = menu
                    if data.get("restaurant_id"):
                        selected_restaurant = {
                            "id": data["restaurant_id"],
                            "name": data.get("restaurant", "Selected restaurant"),
                        }

            answer = result.get("message", "I couldn't complete that request.")
            print("\nGenie:", answer, "\n")

            # Store the real assistant response, not a generic "tool executed" marker.
            history.append({"role": "user", "content": message})
            history.append({"role": "assistant", "content": answer})
            history = history[-12:]

        except Exception as error:
            print("\nFULL ERROR DETAILS:")
            traceback.print_exception(error)


if __name__ == "__main__":
    asyncio.run(main())
