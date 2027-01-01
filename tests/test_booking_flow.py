import unittest
from datetime import date, timedelta
from unittest.mock import Mock, patch

from bson import ObjectId

import app as booking_app


class FlightCursor(list):
    def sort(self, field, direction):
        self[:] = sorted(self, key=lambda flight: flight[field], reverse=direction == -1)
        return self


class BookingFlowTests(unittest.TestCase):
    def setUp(self):
        self.departure = (date.today() + timedelta(days=3)).isoformat()
        self.return_date = (date.today() + timedelta(days=6)).isoformat()
        self.outbound = self.flight("Delhi", "Mumbai", self.departure, "08:15", "10:25", 5499, 16499)
        self.inbound = self.flight("Mumbai", "Delhi", self.return_date, "12:00", "14:00", 6299, 17999)
        self.unrelated = self.flight("Mumbai", "Goa", self.return_date, "17:00", "18:30", 3999, 10999)
        self.flights = [self.outbound, self.inbound, self.unrelated]
        self.collection = Mock()
        self.collection.find.side_effect = lambda query: FlightCursor(
            flight for flight in self.flights if self.matches(flight, query)
        )
        self.collection.find_one.side_effect = lambda query: next(
            (flight for flight in self.flights if self.matches(flight, query)), None
        )
        self.bookings = Mock()
        self.flight_patch = patch.object(booking_app, "flights_collection", self.collection)
        self.booking_patch = patch.object(booking_app, "bookings_collection", self.bookings)
        self.flight_patch.start()
        self.booking_patch.start()
        self.addCleanup(self.flight_patch.stop)
        self.addCleanup(self.booking_patch.stop)
        booking_app.app.config["TESTING"] = True
        self.client = booking_app.app.test_client()

    @staticmethod
    def flight(origin, destination, travel_date, depart, arrive, economy, business):
        return {
            "_id": ObjectId(), "airline": "Elyra Air", "type": "Domestic",
            "from": origin, "to": destination, "date": travel_date,
            "depart": depart, "arrive": arrive,
            "economy": economy, "business": business,
        }

    @staticmethod
    def matches(flight, query):
        return all(
            flight.get(key, "") >= value["$gte"] if isinstance(value, dict)
            else flight.get(key) == value
            for key, value in query.items()
        )

    def test_round_trip_saves_both_legs_and_combined_fare(self):
        response = self.client.get("/results", query_string={
            "from": "Delhi", "to": "Mumbai", "date": self.departure,
            "return_date": self.return_date, "trip_type": "round-trip",
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Choose Round Trip", response.data)
        self.assertIn(b"Mumbai to Delhi", response.data)

        response = self.client.post("/choose-trip", data={
            "outbound_id": str(self.outbound["_id"]), "return_id": str(self.inbound["_id"]),
        })
        self.assertEqual(response.status_code, 302)
        cabin_url = response.location
        self.assertIn(b"Return", self.client.get(cabin_url).data)

        response = self.client.post(cabin_url, data={
            "travel_class": "business", "return_class": "economy",
        })
        self.assertEqual(response.status_code, 302)
        passenger_url = response.location
        self.assertIn(b"22,798", self.client.get(passenger_url).data)

        response = self.client.post(passenger_url, data={
            "name": "Demo Traveler", "email": "traveler@example.com", "phone": "1234567890",
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Combined listed fare: Rs 22,798", response.data)
        self.assertIn(b"No payment was collected", response.data)
        booking = self.bookings.insert_one.call_args.args[0]
        self.assertEqual(booking["trip_type"], "round-trip")
        self.assertEqual(booking["flight_id"], self.outbound["_id"])
        self.assertEqual(booking["return_flight_id"], self.inbound["_id"])
        self.assertEqual((booking["travel_class"], booking["return_class"]), ("Business", "Economy"))
        self.assertEqual(booking["price"], 22798)
        self.assertNotIn("payment_status", booking)

    def test_invalid_return_is_rejected(self):
        too_early = self.flight("Mumbai", "Delhi", self.departure, "09:00", "11:00", 6299, 17999)
        self.flights.append(too_early)
        response = self.client.get("/results", query_string={
            "from": "Delhi", "to": "Mumbai", "date": self.departure,
            "return_date": self.departure, "trip_type": "round-trip",
        })
        self.assertIn(b"No complete round trip", response.data)
        self.assertEqual(self.client.post("/choose-trip", data={
            "outbound_id": str(self.outbound["_id"]), "return_id": str(too_early["_id"]),
        }).status_code, 400)

        response = self.client.get("/results", query_string={
            "from": "Delhi", "to": "Mumbai", "date": self.departure,
            "trip_type": "round-trip",
        })
        self.assertIn(b"Choose a return date", response.data)

        response = self.client.post("/choose-trip", data={
            "outbound_id": str(self.outbound["_id"]), "return_id": str(self.unrelated["_id"]),
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get(
            f'/passenger/{self.outbound["_id"]}?return_flight_id={self.unrelated["_id"]}&return_class=economy'
        ).status_code, 400)
        self.bookings.insert_one.assert_not_called()

    def test_one_way_still_saves_single_leg(self):
        url = f'/passenger/{self.outbound["_id"]}?travel_class=economy'
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(url, data={
            "name": "Demo Traveler", "email": "traveler@example.com", "phone": "1234567890",
        })
        self.assertEqual(response.status_code, 200)
        booking = self.bookings.insert_one.call_args.args[0]
        self.assertEqual(booking["trip_type"], "one-way")
        self.assertEqual(booking["price"], 5499)
        self.assertNotIn("return_flight", booking)


if __name__ == "__main__":
    unittest.main()
