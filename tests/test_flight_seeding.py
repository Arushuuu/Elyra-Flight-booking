import unittest
from datetime import date, timedelta
from unittest.mock import patch

import app as booking_app


class FlightStore:
    def __init__(self, records):
        self.records = records
        self.cleanup_filter = None

    @staticmethod
    def matches(record, query):
        for key, value in query.items():
            if isinstance(value, dict):
                if key not in record:
                    return False
                if "$lt" in value and not record[key] < value["$lt"]:
                    return False
                if "$gte" in value and not record[key] >= value["$gte"]:
                    return False
            elif record.get(key) != value:
                return False
        return True

    def delete_many(self, query):
        self.cleanup_filter = query
        self.records[:] = [record for record in self.records if not self.matches(record, query)]

    def count_documents(self, query, limit):
        return sum(self.matches(record, query) for record in self.records)

    def insert_one(self, record):
        self.records.append(record)


class FlightSeedingTests(unittest.TestCase):
    def test_cleanup_preserves_unmarked_and_non_demo_flights(self):
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        legacy = {"date": yesterday, "airline": "Elyra Air"}
        real = {"date": yesterday, "is_demo": False}
        expired_demo = {"date": yesterday, "is_demo": True}
        future_demo = {"date": tomorrow, "is_demo": True}
        store = FlightStore([legacy, real, expired_demo, future_demo])

        with patch.object(booking_app, "flights_collection", store):
            booking_app.seed_flights()
            first_count = len(store.records)
            booking_app.seed_flights()

        self.assertEqual(store.cleanup_filter, {"is_demo": True, "date": {"$lt": date.today().isoformat()}})
        self.assertIn(legacy, store.records)
        self.assertIn(real, store.records)
        self.assertIn(future_demo, store.records)
        self.assertNotIn(expired_demo, store.records)
        seeded = [record for record in store.records if record is not legacy and record is not real and record is not future_demo]
        self.assertTrue(seeded)
        self.assertTrue(all(record.get("is_demo") is True for record in seeded))
        self.assertEqual(len(store.records), first_count)


if __name__ == "__main__":
    unittest.main()
