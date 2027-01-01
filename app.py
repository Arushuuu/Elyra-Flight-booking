import os
from datetime import date, datetime, timedelta

import requests
from bson import ObjectId
from dotenv import load_dotenv
from flask import Flask, abort, jsonify, redirect, render_template, request, session, url_for
from pymongo import MongoClient
from werkzeug.security import check_password_hash, generate_password_hash

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "elyra-dev-secret")

OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gemma3:1b")

mongo_client = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27017/"))
db = mongo_client[os.getenv("MONGO_DB", "elyra_db")]

users_collection = db["users"]
flights_collection = db["flights"]
bookings_collection = db["bookings"]
chat_logs_collection = db["chat_logs"]


SAMPLE_FLIGHTS = [
    {
        "airline": "Elyra Air",
        "from": "Delhi",
        "to": "Mumbai",
        "depart": "08:15",
        "arrive": "10:25",
        "days_ahead": 3,
        "economy": 5499,
        "business": 16499,
        "type": "Domestic",
    },
    {
        "airline": "Elyra Air",
        "from": "Delhi",
        "to": "Bengaluru",
        "depart": "13:40",
        "arrive": "16:25",
        "days_ahead": 4,
        "economy": 6799,
        "business": 19499,
        "type": "Domestic",
    },
    {
        "airline": "Elyra Air",
        "from": "Mumbai",
        "to": "Goa",
        "depart": "09:30",
        "arrive": "10:45",
        "days_ahead": 5,
        "economy": 3999,
        "business": 10999,
        "type": "Domestic",
    },
    {
        "airline": "Elyra Air",
        "from": "Kolkata",
        "to": "Delhi",
        "depart": "18:05",
        "arrive": "20:25",
        "days_ahead": 6,
        "economy": 6299,
        "business": 17999,
        "type": "Domestic",
    },
    {
        "airline": "Elyra Air",
        "from": "Chennai",
        "to": "Singapore",
        "depart": "23:15",
        "arrive": "06:10",
        "days_ahead": 7,
        "economy": 18499,
        "business": 52999,
        "type": "International",
    },
    {
        "airline": "Elyra Air",
        "from": "Delhi",
        "to": "Dubai",
        "depart": "04:25",
        "arrive": "07:05",
        "days_ahead": 8,
        "economy": 21999,
        "business": 68999,
        "type": "International",
    },
    {
        "airline": "Elyra Air",
        "from": "Bengaluru",
        "to": "London",
        "depart": "02:10",
        "arrive": "11:55",
        "days_ahead": 9,
        "economy": 48999,
        "business": 149999,
        "type": "International",
    },
    {
        "airline": "Elyra Air",
        "from": "Bengaluru",
        "to": "Hyderabad",
        "depart": "10:30",
        "arrive": "11:45",
        "days_ahead": 10,
        "economy": 4499,
        "business": 12999,
        "type": "Domestic",
    },
    {
        "airline": "Elyra Air",
        "from": "Mumbai",
        "to": "Dubai",
        "depart": "07:10",
        "arrive": "09:05",
        "days_ahead": 11,
        "economy": 19999,
        "business": 59999,
        "type": "International",
    },
]

# Reverse legs make each outbound demo route available as a round trip.
SAMPLE_FLIGHTS += [
    {
        **{key: value for key, value in outbound.items() if key not in ("from", "to", "days_ahead")},
        "from": outbound["to"],
        "to": outbound["from"],
        "days_ahead": outbound["days_ahead"] + 3,
    }
    for outbound in SAMPLE_FLIGHTS
]


def seed_flights():
    today_date = date.today()
    today = today_date.isoformat()
    flights_collection.delete_many({"is_demo": True, "date": {"$lt": today}})

    for template in SAMPLE_FLIGHTS:
        route = {
            "is_demo": True,
            "airline": template["airline"],
            "from": template["from"],
            "to": template["to"],
            "date": {"$gte": today},
        }
        if flights_collection.count_documents(route, limit=1):
            continue

        flight = {key: value for key, value in template.items() if key != "days_ahead"}
        flight["is_demo"] = True
        flight["date"] = (today_date + timedelta(days=template["days_ahead"])).isoformat()
        flights_collection.insert_one(flight)


def get_flight(flight_id):
    try:
        return flights_collection.find_one(
            {"_id": ObjectId(flight_id), "date": {"$gte": date.today().isoformat()}}
        )
    except Exception:
        return None


def parse_travel_date(value):
    try:
        return date.fromisoformat(value) if len(value) == 10 else None
    except (TypeError, ValueError):
        return None


def valid_return_flight(outbound, inbound):
    if not inbound or outbound["from"] != inbound["to"] or outbound["to"] != inbound["from"]:
        return False
    outbound_date = parse_travel_date(outbound["date"])
    inbound_date = parse_travel_date(inbound["date"])
    if not outbound_date or not inbound_date or inbound_date < outbound_date:
        return False
    arrival_date = outbound_date + timedelta(days=outbound["arrive"] < outbound["depart"])
    arrival = datetime.combine(arrival_date, datetime.strptime(outbound["arrive"], "%H:%M").time())
    departure = datetime.combine(inbound_date, datetime.strptime(inbound["depart"], "%H:%M").time())
    return departure > arrival


def flight_snapshot(flight):
    return {key: flight[key] for key in ("airline", "from", "to", "depart", "arrive", "date", "type")}


def serialize_flight(flight):
    flight["_id"] = str(flight["_id"])
    return flight


def build_flight_context():
    flights = list(flights_collection.find({"date": {"$gte": date.today().isoformat()}}).sort("date", 1))
    return "\n".join(
        f"{flight['from']} to {flight['to']} on {flight['date']} at {flight['depart']}: "
        f"Economy Rs {flight['economy']}, Business Rs {flight['business']}, {flight['type']}"
        for flight in flights
    )


def fallback_chat(message):
    text = message.lower()
    flights = list(flights_collection.find({"date": {"$gte": date.today().isoformat()}}))

    for flight in flights:
        if flight["from"].lower() in text and flight["to"].lower() in text:
            return (
                f"Yes, Elyra has a {flight['type'].lower()} flight from {flight['from']} to {flight['to']} "
                f"on {flight['date']} at {flight['depart']}. Economy is Rs {flight['economy']:,} "
                f"and Business is Rs {flight['business']:,}."
            )

    if "international" in text:
        routes = sorted({flight["to"] for flight in flights if flight.get("type") == "International"})
        return f"Elyra currently has demo international flights to {', '.join(routes)}."

    if "domestic" in text:
        routes = sorted({f"{flight['from']} to {flight['to']}" for flight in flights if flight.get("type") == "Domestic"})
        return f"Elyra domestic demo routes include {', '.join(routes)}."

    if "price" in text or "fare" in text or "cost" in text:
        return "Elyra demo fares start from Rs 3,999 for domestic flights and Rs 18,499 for international flights."

    return "I can help with Elyra routes, prices, availability, and economy or business class options."


@app.route("/")
def home():
    featured_flights = list(
        flights_collection.find({"date": {"$gte": date.today().isoformat()}})
        .sort("economy", 1)
        .limit(3)
    )
    return render_template("home.html", featured_flights=featured_flights)


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if users_collection.find_one({"email": email}):
            return render_template("signup.html", error="An account with this email already exists.")

        users_collection.insert_one(
            {
                "name": name,
                "email": email,
                "password": generate_password_hash(password),
                "created_at": datetime.now(),
            }
        )
        session["user"] = email
        session["name"] = name
        return redirect(url_for("book"))

    return render_template("signup.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = users_collection.find_one({"email": email})

        if not user or not check_password_hash(user["password"], password):
            return render_template("login.html", error="Invalid email or password.")

        session["user"] = user["email"]
        session["name"] = user.get("name", "Traveler")
        return redirect(url_for("book"))

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


@app.route("/book")
def book():
    today = date.today().isoformat()
    flights = list(flights_collection.find({"date": {"$gte": today}}).sort("date", 1))
    cities = sorted({flight["from"] for flight in flights} | {flight["to"] for flight in flights})
    return render_template("book.html", cities=cities, today=today, upcoming_flights=flights)


@app.route("/results")
def results():
    origin = request.args.get("from", "")
    destination = request.args.get("to", "")
    travel_date = request.args.get("date", "")
    return_date = request.args.get("return_date", "")
    trip_type = request.args.get("trip_type", "one-way")

    departure_day = parse_travel_date(travel_date)
    return_day = parse_travel_date(return_date) if trip_type == "round-trip" else None
    error = None
    if trip_type not in ("one-way", "round-trip") or origin == destination:
        error = "Choose a valid route and trip type."
    elif not departure_day or departure_day < date.today():
        error = "Choose a departure date from today onward."
    elif trip_type == "round-trip" and (not return_day or return_day < departure_day):
        error = "Choose a return date on or after your departure date."

    matches = []
    return_flights = []
    pairs = []
    if not error:
        matches = list(
            flights_collection.find(
                {
                    "from": origin,
                    "to": destination,
                    "date": travel_date,
                }
            ).sort("economy", 1)
        )
        if trip_type == "round-trip":
            return_flights = list(
                flights_collection.find(
                    {"from": destination, "to": origin, "date": return_date}
                ).sort("economy", 1)
            )
            pairs = [
                (outbound, inbound)
                for outbound in matches for inbound in return_flights
                if valid_return_flight(outbound, inbound)
            ]

    return render_template(
        "results.html",
        flights=matches,
        pairs=pairs,
        error=error,
        origin=origin,
        destination=destination,
        travel_date=travel_date,
        return_date=return_date,
        trip_type=trip_type,
    )


@app.post("/choose-trip")
def choose_trip():
    outbound = get_flight(request.form.get("outbound_id", ""))
    inbound = get_flight(request.form.get("return_id", ""))
    if not outbound or not valid_return_flight(outbound, inbound):
        abort(400)
    return redirect(url_for("select_class", flight_id=str(outbound["_id"]), return_flight_id=str(inbound["_id"])))


@app.route("/select/<flight_id>", methods=["GET", "POST"])
def select_class(flight_id):
    flight = get_flight(flight_id)
    if not flight:
        return redirect(url_for("book"))

    return_flight_id = request.args.get("return_flight_id")
    return_flight = get_flight(return_flight_id) if return_flight_id else None
    if return_flight_id and not valid_return_flight(flight, return_flight):
        abort(400)

    if request.method == "POST":
        travel_class = request.form.get("travel_class", "economy")
        return_class = request.form.get("return_class", "economy") if return_flight else None
        if travel_class not in ("economy", "business") or (return_flight and return_class not in ("economy", "business")):
            abort(400)
        return redirect(url_for("passenger", flight_id=flight_id, travel_class=travel_class,
                                return_flight_id=return_flight_id, return_class=return_class))

    return render_template("select_class.html", flight=flight, return_flight=return_flight)


@app.route("/passenger/<flight_id>", methods=["GET", "POST"])
def passenger(flight_id):
    flight = get_flight(flight_id)
    travel_class = request.args.get("travel_class", "economy")

    if not flight:
        return redirect(url_for("book"))
    if travel_class not in ("economy", "business"):
        abort(400)

    return_flight_id = request.args.get("return_flight_id")
    return_flight = get_flight(return_flight_id) if return_flight_id else None
    return_class = request.args.get("return_class") if return_flight else None
    if (return_flight_id and not valid_return_flight(flight, return_flight)) or (return_flight and return_class not in ("economy", "business")):
        abort(400)

    outbound_price = flight[travel_class]
    return_price = return_flight[return_class] if return_flight else 0
    price = outbound_price + return_price

    if request.method == "POST":
        booking = {
            "user_email": session.get("user"),
            "name": request.form.get("name", "").strip(),
            "email": request.form.get("email", "").strip().lower(),
            "phone": request.form.get("phone", "").strip(),
            "flight_id": flight["_id"],
            "flight": flight_snapshot(flight),
            "trip_type": "round-trip" if return_flight else "one-way",
            "travel_class": travel_class.title(),
            "price": price,
            "created_at": datetime.now(),
        }
        if return_flight:
            booking.update({
                "return_flight_id": return_flight["_id"],
                "return_flight": flight_snapshot(return_flight),
                "return_class": return_class.title(),
                "outbound_price": outbound_price,
                "return_price": return_price,
            })

        bookings_collection.insert_one(booking)
        return render_template("confirmation.html", booking=booking)

    return render_template("passenger.html", flight=flight, travel_class=travel_class,
                           return_flight=return_flight, return_class=return_class,
                           outbound_price=outbound_price, return_price=return_price, price=price)


@app.post("/chat")
def chat():
    user_message = request.json.get("message", "").strip()

    if not user_message:
        return jsonify({"reply": "Please ask me something about Elyra flights."})

    prompt = f"""
You are Elyra's airline assistant.
Elyra is a premium airline offering reasonable domestic and international flights from India.
Answer customer questions about routes, prices, availability, and cabin classes.
Use only the flight data below.
If a route is not available, say it is not available in the current demo data and suggest using the booking search.
Keep answers short, friendly, and useful.

Flight data:
{build_flight_context()}

Customer question:
{user_message}
"""

    try:
        response = requests.post(
            "http://localhost:11434/api/generate",
            json={
                "model": OLLAMA_MODEL,
                "prompt": prompt,
                "stream": False,
            },
            timeout=20,
        )
        response.raise_for_status()
        reply = response.json().get("response", "Sorry, I could not generate a response.").strip()
    except requests.RequestException:
        reply = fallback_chat(user_message)

    chat_logs_collection.insert_one(
        {
            "message": user_message,
            "reply": reply,
            "model": OLLAMA_MODEL,
            "created_at": datetime.now(),
        }
    )

    return jsonify({"reply": reply})


if __name__ == "__main__":
    seed_flights()
    app.run(debug=True)
