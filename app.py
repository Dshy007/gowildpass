"""
GoWild! Flight Finder - Flask Web Application

A personal tool for finding the cheapest Frontier Airlines GoWild! pass flights
when destination is flexible. Searches all Frontier destinations from a given
origin and displays results sorted by cost.
"""

import os
import threading
from datetime import datetime, timedelta
from flask import Flask, render_template, request, jsonify
from gowild_scraper import GoWildScraper, FRONTIER_DESTINATIONS

app = Flask(__name__)

# -----------------------------------------------------------------------------
# In-memory storage for search results and progress
# -----------------------------------------------------------------------------
search_state = {
    "results": None,
    "in_progress": False,
    "progress": {"current": 0, "total": 0, "destination": ""},
    "error": None
}


def get_default_dates():
    """Generate sensible default dates for the search form."""
    today = datetime.now()
    # Default outbound: 3 days from now (GoWild! shows near-term availability)
    outbound_start = (today + timedelta(days=3)).strftime("%Y-%m-%d")
    # Default return: 7 days from now
    return_start = (today + timedelta(days=7)).strftime("%Y-%m-%d")

    return {
        "outbound_start": outbound_start,
        "return_start": return_start
    }


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------
@app.route("/")
def index():
    """Render the main search form."""
    defaults = get_default_dates()
    return render_template(
        "index.html",
        destinations=sorted(FRONTIER_DESTINATIONS),
        defaults=defaults
    )


@app.route("/search", methods=["POST"])
def search():
    """
    Start a flight search in a background thread.

    Accepts form data with origin and date ranges, then kicks off
    the scraper asynchronously so the UI remains responsive.
    """
    global search_state

    # Prevent multiple concurrent searches
    if search_state["in_progress"]:
        return jsonify({"error": "Search already in progress"}), 400

    # Parse form data - single dates for one-way flights
    origin = request.form.get("origin", "MCI").upper().strip()
    outbound_date = request.form.get("outbound_date")
    return_date = request.form.get("return_date")

    # Validate inputs
    if not all([outbound_date, return_date]):
        return jsonify({"error": "Both date fields are required"}), 400

    if len(origin) != 3:
        return jsonify({"error": "Origin must be a 3-letter airport code"}), 400

    # Reset state
    search_state["results"] = None
    search_state["in_progress"] = True
    search_state["progress"] = {"current": 0, "total": 0, "destination": ""}
    search_state["error"] = None

    # Progress callback for the scraper
    def update_progress(current, total, destination):
        search_state["progress"] = {
            "current": current,
            "total": total,
            "destination": destination
        }

    # Background search function
    def run_search():
        global search_state
        try:
            scraper = GoWildScraper(cookies_path="cookies.json")
            results = scraper.search_all_destinations(
                origin=origin,
                outbound_date=outbound_date,
                return_date=return_date,
                progress_callback=update_progress
            )
            # Convert DataFrame to list of dicts for JSON serialization
            search_state["results"] = results.to_dict("records")
        except FileNotFoundError as e:
            search_state["error"] = str(e)
        except Exception as e:
            search_state["error"] = f"Search failed: {str(e)}"
        finally:
            search_state["in_progress"] = False

    # Start background thread
    thread = threading.Thread(target=run_search, daemon=True)
    thread.start()

    return jsonify({"status": "started"})


@app.route("/progress")
def progress():
    """Return current search progress for polling."""
    return jsonify({
        "in_progress": search_state["in_progress"],
        "progress": search_state["progress"],
        "error": search_state["error"]
    })


@app.route("/results")
def results():
    """Return search results."""
    return jsonify({
        "results": search_state["results"],
        "error": search_state["error"]
    })


# -----------------------------------------------------------------------------
# Entry point
# -----------------------------------------------------------------------------
if __name__ == "__main__":
    # Check for cookies file
    if not os.path.exists("cookies.json"):
        print("=" * 60)
        print("WARNING: cookies.json not found!")
        print("")
        print("To use this app, you need to export your Frontier session")
        print("cookies after logging in. You can use a browser extension")
        print("like 'Cookie-Editor' or 'EditThisCookie' to export cookies")
        print("as JSON format.")
        print("")
        print("Steps:")
        print("1. Log into flyfrontier.com in your browser")
        print("2. Export cookies using a browser extension")
        print("3. Save as 'cookies.json' in this directory")
        print("=" * 60)

    # Run Flask development server
    app.run(debug=True, host="127.0.0.1", port=5000)
