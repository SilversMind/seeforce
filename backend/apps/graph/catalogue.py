def public_catalogue(features_json) -> dict:
    """Shape a stored catalogue for the project payload; no catalogue is an empty one, never an error."""
    categories = (features_json or {}).get("categories") or []
    return {
        "categories": [
            {
                "name": category.get("name", ""),
                "features": [
                    {
                        "id": feature.get("id"),
                        "name": feature.get("name"),
                        "intent": feature.get("intent"),
                        "kind": feature.get("kind"),
                        "components": feature.get("components") or [],
                        "reviewed": bool(feature.get("reviewed_at")),
                        # Served as stored: the reader numbers the steps by their position.
                        "paths": feature.get("paths") or [],
                    }
                    for feature in category.get("features") or []
                ],
            }
            for category in categories
        ]
    }
