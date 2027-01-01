const tripOptions = document.querySelectorAll('input[name="trip_type"]');
const departureDate = document.getElementById("departureDate");
const returnDate = document.getElementById("returnDate");
const returnDateField = document.getElementById("returnDateField");

function updateTripDates() {
  const isRoundTrip = document.querySelector('input[name="trip_type"]:checked').value === "round-trip";
  returnDateField.hidden = !isRoundTrip;
  returnDate.disabled = !isRoundTrip;
  returnDate.required = isRoundTrip;
  returnDate.min = departureDate.value || departureDate.min;
  if (returnDate.value && returnDate.value < returnDate.min) returnDate.value = "";
}

tripOptions.forEach((option) => option.addEventListener("change", updateTripDates));
departureDate.addEventListener("change", updateTripDates);
updateTripDates();
