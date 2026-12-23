function parseCoordinate(value, minimum, maximum) {
  if (typeof value !== "number" && typeof value !== "string") return null;
  const normalizedValue =
    typeof value === "string" ? value.trim() : value;
  if (
    typeof normalizedValue === "string" &&
    !/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(normalizedValue)
  ) {
    return null;
  }

  const coordinate = Number(normalizedValue);
  if (
    !Number.isFinite(coordinate) ||
    coordinate < minimum ||
    coordinate > maximum
  ) {
    return null;
  }

  return coordinate;
}

export function getValidLocationCoordinates(latitude, longitude) {
  const validLatitude = parseCoordinate(latitude, -90, 90);
  const validLongitude = parseCoordinate(longitude, -180, 180);
  if (validLatitude === null || validLongitude === null) return null;

  return { latitude: validLatitude, longitude: validLongitude };
}

export function formatLocationCoordinate(value, axis) {
  const limits =
    axis === "latitude"
      ? [-90, 90]
      : axis === "longitude"
        ? [-180, 180]
        : null;
  if (!limits) return null;

  const coordinate = parseCoordinate(value, limits[0], limits[1]);
  return coordinate === null ? null : `${coordinate}°`;
}

export function buildGoogleMapsUrl(latitude, longitude) {
  const coordinates = getValidLocationCoordinates(latitude, longitude);
  if (!coordinates) return null;

  const query = encodeURIComponent(
    `${coordinates.latitude},${coordinates.longitude}`
  );
  return `https://www.google.com/maps/search/?api=1&query=${query}`;
}

export function getLocationDisplayLabel(locationName, locationAddress) {
  const name = normalizeLocationText(locationName);
  const address = normalizeLocationText(locationAddress);
  return name || address || "Shared location";
}

function normalizeLocationText(value) {
  return typeof value === "string" && value.trim() ? value.trim() : "";
}
