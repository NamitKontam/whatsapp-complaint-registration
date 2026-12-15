import assert from "node:assert/strict";
import test from "node:test";

import {
  buildGoogleMapsUrl,
  formatLocationCoordinate,
  getLocationDisplayLabel,
  getValidLocationCoordinates,
} from "./locationDisplay.js";
import { sortConversationTimeline } from "./conversationTimeline.js";

test("valid positive coordinates are normalized", () => {
  assert.deepEqual(getValidLocationCoordinates("37.7749", "122.4194"), {
    latitude: 37.7749,
    longitude: 122.4194,
  });
});

test("valid negative coordinates are accepted", () => {
  assert.deepEqual(getValidLocationCoordinates(-45.5, -120.25), {
    latitude: -45.5,
    longitude: -120.25,
  });
});

test("latitude and longitude boundary values are accepted", () => {
  assert.deepEqual(getValidLocationCoordinates(90, 180), {
    latitude: 90,
    longitude: 180,
  });
  assert.deepEqual(getValidLocationCoordinates(-90, -180), {
    latitude: -90,
    longitude: -180,
  });
});

test("missing latitude or longitude invalidates the coordinate pair", () => {
  assert.equal(getValidLocationCoordinates(null, 10), null);
  assert.equal(getValidLocationCoordinates(10, undefined), null);
  assert.equal(getValidLocationCoordinates("", 10), null);
});

test("non-numeric coordinate values are rejected", () => {
  assert.equal(getValidLocationCoordinates("north", 10), null);
  assert.equal(getValidLocationCoordinates(10, "west"), null);
  assert.equal(getValidLocationCoordinates("0x10", 10), null);
  assert.equal(getValidLocationCoordinates(true, 10), null);
  assert.equal(getValidLocationCoordinates(Infinity, 10), null);
});

test("out-of-range latitude and longitude values are rejected", () => {
  assert.equal(getValidLocationCoordinates(90.0001, 10), null);
  assert.equal(getValidLocationCoordinates(-90.0001, 10), null);
  assert.equal(getValidLocationCoordinates(10, 180.0001), null);
  assert.equal(getValidLocationCoordinates(10, -180.0001), null);
});

test("Google Maps URL uses only safely encoded validated coordinates", () => {
  assert.equal(
    buildGoogleMapsUrl(37.7749, -122.4194),
    "https://www.google.com/maps/search/?api=1&query=37.7749%2C-122.4194"
  );
  assert.equal(
    buildGoogleMapsUrl(-90, 180),
    "https://www.google.com/maps/search/?api=1&query=-90%2C180"
  );
});

test("missing or invalid coordinates do not produce a Maps URL", () => {
  assert.equal(buildGoogleMapsUrl(null, -122.4), null);
  assert.equal(buildGoogleMapsUrl(37.7, "unknown"), null);
  assert.equal(buildGoogleMapsUrl(91, 0), null);
  assert.equal(buildGoogleMapsUrl(0, -181), null);
});

test("coordinate formatting omits invalid values", () => {
  assert.equal(formatLocationCoordinate("37.5", "latitude"), "37.5°");
  assert.equal(formatLocationCoordinate(-122.4, "longitude"), "-122.4°");
  assert.equal(formatLocationCoordinate(91, "latitude"), null);
  assert.equal(formatLocationCoordinate(10, "unknown"), null);
});

test("location labels prefer name, then address, then a shared-location fallback", () => {
  assert.equal(
    getLocationDisplayLabel("  Office  ", "Main Street"),
    "Office"
  );
  assert.equal(getLocationDisplayLabel("", " Main Street "), "Main Street");
  assert.equal(getLocationDisplayLabel(null, "   "), "Shared location");
});

test("location timeline entries retain their timestamps when sorted", () => {
  const timestamp = "2026-12-15T10:00:00Z";
  const locationMessage = {
    id: "location-1",
    direction: "INBOUND",
    message_type: "LOCATION",
    effective_timestamp: timestamp,
  };
  assert.equal(
    sortConversationTimeline([locationMessage])[0].effective_timestamp,
    timestamp
  );
});
