"""Profile guardrails used by both FastAPI and MCP."""
import re

from models import User, Dish


def normalize_diet(value):
    key = re.sub(r"[\s_-]+", "", str(value or "").strip().lower())
    return {
        "vegetarian": "veg", "veg": "veg",
        "jainfriendly": "jain", "jain": "jain",
        "egg": "eggetarian", "eggetarian": "eggetarian",
        "nonvegetarian": "nonveg", "nonveg": "nonveg",
    }.get(key, key)


def normalize_allergens(values):
    """Canonicalize common singular/plural and dataset spelling variants."""
    if isinstance(values, str):
        values = [values]
    aliases = {
        "peanuts": "peanut", "groundnut": "peanut", "groundnuts": "peanut",
        "treenut": "tree_nut", "treenuts": "tree_nut", "tree_nuts": "tree_nut",
        "eggs": "egg", "milk": "dairy", "soybeans": "soy", "soya": "soy",
        "sesame_seeds": "sesame", "sesame_seed": "sesame",
    }
    normalized = set()
    for value in values or []:
        if value is None:
            continue
        key = re.sub(r"[\s-]+", "_", str(value).strip().lower())
        if key:
            normalized.add(aliases.get(key, key))
    return normalized


def validate_dish(user: User, dish: Dish):
    errors = []
    diet = normalize_diet(user.diet)
    veg_type = normalize_diet(dish.veg_type)
    if str(dish.veg_type or "").strip().lower() == "egg":
        veg_type = "egg"

    if diet == "veg" and veg_type != "veg":
        errors.append("Dish is not vegetarian")
    elif diet == "jain" and (veg_type != "veg" or not dish.jain_friendly):
        errors.append("Dish is not Jain-friendly")
    elif diet == "eggetarian" and veg_type not in ["veg", "egg"]:
        errors.append("Dish is not eggetarian-friendly")

    conflicts = normalize_allergens(dish.allergens) & normalize_allergens(user.allergens)
    if conflicts:
        errors.append("Allergen conflict: " + ", ".join(sorted(conflicts)))
    return {"allowed": not errors, "errors": errors}


def validate_budget(user: User, total: int):
    if total > user.budget:
        return {"allowed": False, "message": "Order exceeds your budget",
                "budget": user.budget, "total": total}
    return {"allowed": True, "message": "Order is within budget"}
