import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let resolveComplaintCustomerDisplay;
let resolveRecentComplaintCustomerDisplay;
let ComplaintCustomerIdentity;

before(async () => {
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const [complaintsPage, recentComplaints, complaintDetail] = await Promise.all([
    server.ssrLoadModule("/src/pages/ComplaintsPage.jsx"),
    server.ssrLoadModule("/src/components/RecentComplaints.jsx"),
    server.ssrLoadModule("/src/pages/ComplaintDetailPage.jsx"),
  ]);
  resolveComplaintCustomerDisplay =
    complaintsPage.resolveComplaintCustomerDisplay;
  resolveRecentComplaintCustomerDisplay =
    recentComplaints.resolveRecentComplaintCustomerDisplay;
  ComplaintCustomerIdentity = complaintDetail.ComplaintCustomerIdentity;
});

after(async () => {
  if (server) {
    await server.close();
  }
});

const complaintItem = {
  customer_name: "Canonical Customer",
  whatsapp_profile_name: "WhatsApp Profile",
  whatsapp_number: "+919834264017",
};

test("complaint list and recent complaints use the canonical API customer name", () => {
  assert.equal(
    resolveComplaintCustomerDisplay(complaintItem).label,
    "Canonical Customer"
  );
  assert.equal(
    resolveRecentComplaintCustomerDisplay(complaintItem).label,
    "Canonical Customer"
  );
});

test("the API customer name is not replaced when it contains the phone fallback", () => {
  const item = {
    ...complaintItem,
    customer_name: "+919834264017",
  };
  assert.equal(
    resolveComplaintCustomerDisplay(item).label,
    "+919834264017"
  );
  assert.equal(
    resolveRecentComplaintCustomerDisplay(item).label,
    "+919834264017"
  );
});

test("complaint detail shows the same API customer name with the number secondarily", () => {
  const markup = renderToStaticMarkup(
    createElement(ComplaintCustomerIdentity, {
      customerName: complaintItem.customer_name,
      whatsappNumber: complaintItem.whatsapp_number,
    })
  );
  assert.match(markup, /Canonical Customer/);
  assert.match(markup, /\+91 98342 64017/);
  assert.ok(
    markup.indexOf("Canonical Customer") < markup.indexOf("+91 98342 64017")
  );

  const phoneFallbackMarkup = renderToStaticMarkup(
    createElement(ComplaintCustomerIdentity, {
      customerName: complaintItem.whatsapp_number,
      whatsappNumber: complaintItem.whatsapp_number,
    })
  );
  assert.match(phoneFallbackMarkup, /\+919834264017/);
  assert.doesNotMatch(phoneFallbackMarkup, / • /);
});
