"""Place names, shared by scoring and the visa check so both read a location the same way."""

INDIA_PLACES = [
    "india", "chennai", "coimbatore", "bangalore", "bengaluru", "hyderabad", "pune", "mumbai", "navi mumbai", "thane",
    "delhi", "new delhi", "ncr", "noida", "greater noida", "gurgaon", "gurugram", "ghaziabad", "faridabad", "ahmedabad",
    "gandhinagar", "vadodara", "surat", "rajkot", "kochi", "cochin", "trivandrum", "thiruvananthapuram", "kozhikode",
    "calicut", "kolkata", "patna", "lucknow", "jaipur", "indore", "bhopal", "nagpur", "chandigarh", "mohali",
    "bhubaneswar", "visakhapatnam", "vijayawada", "mysore", "mysuru", "mangalore", "madurai", "tiruppur", "salem",
    "trichy", "tiruchirappalli", "goa",
    "tamil nadu", "kerala", "karnataka", "gujarat", "maharashtra", "telangana", "andhra pradesh", "haryana", "bihar",
    "uttar pradesh", "west bengal", "rajasthan", "madhya pradesh", "punjab", "odisha", "assam", "jharkhand", "uttarakhand",
]

EUROPE_PLACES = [
    "europe", "european economic area", "eu", "germany", "netherlands", "belgium", "france", "spain", "portugal", "italy",
    "ireland", "poland", "sweden", "denmark", "norway", "finland", "austria", "switzerland", "luxembourg", "czechia",
    "romania", "greece", "hungary", "cyprus", "estonia", "lithuania", "latvia", "united kingdom", "uk", "england",
    "berlin", "munich", "hamburg", "frankfurt", "cologne", "ulm", "stuttgart", "amsterdam", "rotterdam", "utrecht",
    "brussels", "antwerp", "ghent", "aalst", "opwijk", "sint-niklaas", "st-niklaas", "grobbendonk", "leuven", "paris",
    "lyon", "toulouse", "angers", "nantes", "bordeaux", "lille", "marseille", "chambéry", "chambery", "madrid", "barcelona",
    "valencia", "lisbon", "porto", "milan", "rome", "turin", "dublin", "warsaw", "krakow", "wroclaw", "prague",
    "vienna", "zurich", "geneva", "strassen", "limassol", "nicosia", "london", "manchester",
]

GULF_AND_ASIA = {
    "UAE": ["uae", "united arab emirates", "dubai", "abu dhabi", "sharjah"],
    "Singapore": ["singapore"],
    "Saudi Arabia": ["saudi", "ksa", "riyadh", "jeddah"],
    "Qatar": ["qatar", "doha"],
    "Oman": ["oman", "muscat"], "Bahrain": ["bahrain", "manama"], "Kuwait": ["kuwait"],
    "Malaysia": ["malaysia", "kuala lumpur", "petaling jaya"],
    "Philippines": ["philippines", "manila", "quezon"],
    "Indonesia": ["indonesia", "jakarta"],
    "Japan": ["japan", "tokyo", "osaka"],
    "Australia": ["australia", "sydney", "melbourne"],
    "Canada": ["canada", "toronto", "vancouver"],
    "Egypt": ["egypt", "cairo"],
    "Jordan": ["jordan", "amman"],
}

# Chennai's own areas, as job boards often write them ("Guindy", "OMR") without the city.
CHENNAI_AREAS = ["chennai", "guindy", "omr", "old mahabalipuram road", "sholinganallur", "siruseri", "perungudi", "taramani",
                 "thoraipakkam", "velachery", "porur", "tambaram", "ambattur", "nungambakkam", "t nagar", "t. nagar",
                 "anna nagar", "egmore", "mount road", "alwarpet", "teynampet", "adyar", "guduvanchery", "sriperumbudur"]

UK_PLACES = ["united kingdom", "uk", "england", "scotland", "wales", "northern ireland", "britain", "london", "manchester",
             "birmingham", "edinburgh", "glasgow", "leeds", "bristol", "cambridge", "oxford", "reading", "liverpool",
             "belfast", "cardiff", "sheffield", "nottingham", "milton keynes", "newcastle", "leicester", "southampton"]

# US state codes as written after a city ("Austin, TX"). IN (Indiana) is left out: "Pune, IN" means India.
US_STATES = ["al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga", "hi", "id", "il", "ia", "ks", "ky", "la", "me",
             "md", "ma", "mi", "mn", "ms", "mo", "mt", "ne", "nv", "nh", "nj", "nm", "ny", "nc", "nd", "oh", "ok", "or",
             "pa", "ri", "sc", "sd", "tn", "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy", "dc"]
US_PLACES = ["usa", "united states", "u.s.", "america", "new york", "san francisco", "seattle", "austin", "boston",
             "chicago", "los angeles", "atlanta", "dallas", "houston", "denver", "miami", "washington dc"]


def us_state_code(location: str) -> bool:
    """'Austin, TX' or 'Jersey City, NJ 07302': a two-letter US state after a comma."""
    import re
    return bool(re.search(r",\s*(" + "|".join(US_STATES) + r")\b(?:\s*\d{5})?\s*(?:,|$|\))", (location or "").lower()))
