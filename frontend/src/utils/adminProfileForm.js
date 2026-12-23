export const ADMIN_EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function validateAdminProfileForm(values) {
  const errors = {};
  const name = typeof values.name === "string" ? values.name.trim() : "";
  const email = typeof values.email === "string" ? values.email.trim() : "";

  if (!name) {
    errors.name = "Name is required.";
  } else if (name.length > 255) {
    errors.name = "Name must be 255 characters or fewer.";
  }

  if (!email) {
    errors.email = "Email is required.";
  } else if (email.length > 255) {
    errors.email = "Email must be 255 characters or fewer.";
  } else if (!ADMIN_EMAIL_PATTERN.test(email)) {
    errors.email = "Enter a valid email address.";
  }

  return errors;
}

export function buildAdminProfilePayload(values, original) {
  const name = values.name.trim();
  const email = values.email.trim();
  const payload = {};

  if (name !== original.name) payload.name = name;
  if (email.toLowerCase() !== original.email.trim().toLowerCase()) {
    payload.email = email;
  }
  return Object.keys(payload).length ? payload : null;
}
