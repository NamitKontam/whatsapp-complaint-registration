const PHONE_SEPARATORS = /[\s().-]/g;
const INTERNATIONAL_PHONE_PATTERN = /^\+[1-9]\d{7,14}$/;

export function isWhatsAppPhoneNumber(value) {
  if (typeof value !== "string") return false;
  const compact = value.trim().replace(PHONE_SEPARATORS, "");
  return INTERNATIONAL_PHONE_PATTERN.test(compact);
}

export function formatWhatsAppPhoneNumber(value) {
  if (typeof value !== "string") return "—";

  const trimmed = value.trim();
  if (!trimmed) return "—";

  const compact = trimmed.replace(PHONE_SEPARATORS, "");
  const indianNumber = compact.match(/^\+91(\d{10})$/);
  if (!indianNumber) return trimmed;

  const nationalNumber = indianNumber[1];
  return `+91 ${nationalNumber.slice(0, 5)} ${nationalNumber.slice(5)}`;
}
