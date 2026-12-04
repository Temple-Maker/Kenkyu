"""Ask Grok to search X (read-only) for founder mentions of the three companies.

Setup:
    pip install openai
    export XAI_API_KEY=...        # your own key from the xAI console; never paste it into a chat

Run:
    python3 grok_x_search.py

Writes grok_x_results.json (full raw responses, for the evidence log) and prints a summary.
UNTESTED: written from xAI's public docs for the Responses API `x_search` tool; it could not
be run in the environment it was written in. If the model name is rejected, replace MODEL
with a current one from the xAI console.

This only reads public posts. It cannot post, follow, like or message anyone.
"""
import json
import os

from openai import OpenAI

MODEL = "grok-4.7"   # as shown in xAI's docs on 3 Dec 2026; change if unavailable

RULES = (
    "You are doing passive research. Search X posts and profiles only. "
    "Report ONLY people whom a post or profile bio explicitly ties to this exact company "
    "as founder, co-founder, CEO or other officer. For each one give: name, X handle, role as "
    "stated, the post or profile URL, the post date, and the exact words that state the role. "
    "If you find nobody, answer 'NONE FOUND' and list the searches you ran. Do not guess, do not "
    "infer from similar company names, and list any similarly named companies separately under "
    "'LOOKALIKES (not the target)'. A registered agent or incorporation service does not count."
)

CASES = {
    "kotetsu": "Company: Kotetsu Robotics, Inc. (website kotetsu.ai, Los Angeles, humanoid robots, "
               "incorporated in Delaware in August 2026). Also check whether anyone named 'Carter' "
               "is tied to it. Search terms to try: \"Kotetsu Robotics\", \"kotetsu.ai\".",
    "freedom": "Company: Freedom, legal name Freedom Technology, Inc. (website freedom-hr.com, New York, "
               "free AI-native payroll, benefits and HR software for startups; seed investors reported "
               "as Max Ventures and Four Cities Capital). NOT the distraction-blocking app Freedom "
               "(freedom.to), NOT Freedom HR Solutions, NOT any insurance agency. Search terms to try: "
               "\"freedom-hr.com\", \"Freedom\" \"free payroll\", \"Freedom Technology, Inc.\".",
    "nautomic": "Company: Nautomic (website nautomic.co; AI data-centre modules at sea powered by small "
                "modular reactors). NOT Atomarine, which is a different company unless a post explicitly "
                "links the two. Search terms to try: \"Nautomic\", \"nautomic.co\".",
}


def main() -> None:
    client = OpenAI(api_key=os.environ["XAI_API_KEY"], base_url="https://api.x.ai/v1", timeout=180)
    results = {}
    for case_id, description in CASES.items():
        response = client.responses.create(
            model=MODEL,
            input=[{"role": "user", "content": f"{RULES}\n\n{description}"}],
            tools=[{"type": "x_search"}],
        )
        results[case_id] = json.loads(response.model_dump_json())
        print(f"\n===== {case_id} =====\n{response.output_text}")
    with open("grok_x_results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
    print("\nSaved raw responses to grok_x_results.json")


if __name__ == "__main__":
    main()
