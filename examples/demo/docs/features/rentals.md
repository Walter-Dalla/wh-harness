---
aliases: [Rentals, Pickup]
---

# Rentals, pickup and return

A member rents a tool for a pickup window and brings it back on the return date; each rental takes one tool off the rack.

## Invariants

- A tool is never in two rentals on the same day.

## Entry symbols

Backend: `RentalService`, `Rental`, `PickupWindow`.

## Interactions

- **Inventory** ([inventory.md](inventory.md)): each rental takes a `RackSlot`; cancel releases it.
- **Membership** ([membership.md](membership.md)): a return on time adds member points.
