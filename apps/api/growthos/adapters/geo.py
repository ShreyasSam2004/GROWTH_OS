"""City centres and neighbourhood names used for map framing and demo data. Coordinates are approximate
neighbourhood centres, not property locations."""

CITY_CENTRES: dict[str, tuple[float, float]] = {
    "chennai": (13.0604, 80.2496), "bengaluru": (12.9716, 77.5946), "bangalore": (12.9716, 77.5946),
    "coimbatore": (11.0168, 76.9558), "madurai": (9.9252, 78.1198), "hyderabad": (17.3850, 78.4867),
    "mumbai": (19.0760, 72.8777), "pune": (18.5204, 73.8567), "delhi": (28.6139, 77.2090), "kochi": (9.9312, 76.2673),
    "kolkata": (22.5726, 88.3639), "ahmedabad": (23.0225, 72.5714), "tiruchirappalli": (10.7905, 78.7047),
}
# (name, lat, lng, character) where character drives demo signals only
CHENNAI = (
    ("Anna Nagar", 13.0850, 80.2101, "residential"), ("Adyar", 13.0012, 80.2565, "residential"),
    ("Velachery", 12.9815, 80.2180, "residential"), ("Tambaram", 12.9249, 80.1000, "residential"),
    ("Porur", 13.0382, 80.1565, "residential"), ("Sholinganallur", 12.9010, 80.2279, "residential"),
    ("Medavakkam", 12.9200, 80.1920, "residential"), ("Ambattur", 13.1143, 80.1548, "commercial"),
    ("Guindy", 13.0067, 80.2206, "commercial"), ("Sriperumbudur", 12.9675, 79.9419, "commercial"),
    ("Perungudi", 12.9654, 80.2461, "commercial"), ("Maraimalai Nagar", 12.7930, 80.0250, "commercial"),
)


def centre(city: str) -> tuple[float, float] | None:
    return CITY_CENTRES.get(city.strip().lower())


def neighbourhoods(city: str) -> list[tuple[str, float, float, str]]:
    if city.strip().lower() == "chennai":
        return list(CHENNAI)
    lat, lng = centre(city) or (20.5937, 78.9629)
    grid = (("North", .07, 0, "residential"), ("South", -.07, .01, "residential"), ("East", .01, .06, "residential"),
            ("West", 0, -.07, "residential"), ("Industrial Estate", .05, -.08, "commercial"), ("Tech Park", -.06, .07, "commercial"))
    return [(f"{city} {n}", lat + a, lng + b, k) for n, a, b, k in grid]
