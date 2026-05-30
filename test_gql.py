"""
Final test: Sort x Language cross-product to maximize extraction.
"""
import requests, time

CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"
GQL_URL = "https://gql.twitch.tv/gql"
HEADERS = {
    "Client-Id": CLIENT_ID,
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
}

def gql(query):
    r = requests.post(GQL_URL, headers=HEADERS, json={"query": query}, timeout=15)
    return r.json()

all_logins = set()

LANGUAGES = [
    "English", "Spanish", "French", "German", "Russian", "Korean",
    "Japanese", "Portuguese", "Italian", "Turkish", "Arabic", "Thai",
    "Polish", "Swedish", "Chinese", "Dutch", "Czech", "Danish",
    "Finnish", "Greek", "Hindi", "Hungarian", "Indonesian", "Malay",
    "Norwegian", "Romanian", "Slovak", "Ukrainian", "Vietnamese", "Filipino",
]
SORTS = ["VIEWER_COUNT", "VIEWER_COUNT_ASC", "RECENT"]

print("Sort x Language cross-product for Just Chatting")
print("=" * 60)

# Phase 1: No tags, all 3 sorts
print("\nPhase 1: Sort fan-out (no language filter)")
for sort in SORTS:
    q = f'''{{
      game(name: "Just Chatting") {{
        streams(first: 100, options: {{ sort: {sort} }}) {{
          edges {{ node {{ broadcaster {{ login }} }} }}
        }}
      }}
    }}'''
    data = gql(q)
    if "errors" not in data:
        edges = data.get("data",{}).get("game",{}).get("streams",{}).get("edges",[])
        new = sum(1 for e in edges if e["node"]["broadcaster"]["login"] not in all_logins)
        for e in edges:
            all_logins.add(e["node"]["broadcaster"]["login"])
        print(f"  {sort:20} -> {len(edges)} streams, +{new} new = {len(all_logins)} total")
    time.sleep(0.3)

# Phase 2: Each language x each sort
print(f"\nPhase 2: Language x Sort cross-product ({len(LANGUAGES)} languages x {len(SORTS)} sorts)")
for lang in LANGUAGES:
    lang_new = 0
    for sort in SORTS:
        q = f'''{{
          game(name: "Just Chatting") {{
            streams(first: 100, options: {{ sort: {sort}, freeformTags: ["{lang}"] }}) {{
              edges {{ node {{ broadcaster {{ login }} }} }}
            }}
          }}
        }}'''
        data = gql(q)
        if "errors" not in data:
            edges = data.get("data",{}).get("game",{}).get("streams",{}).get("edges",[])
            new = sum(1 for e in edges if e["node"]["broadcaster"]["login"] not in all_logins)
            for e in edges:
                all_logins.add(e["node"]["broadcaster"]["login"])
            lang_new += new
        time.sleep(0.2)
    
    if lang_new > 0:
        print(f"  {lang:15} -> +{lang_new} new = {len(all_logins)} total")

print(f"\n{'='*60}")
print(f"FINAL: {len(all_logins)} unique streamers from Just Chatting")
print(f"{'='*60}")
