# Glossary — business language ↔ code language

## Rentals

| Business | Code | Avoid / note |
|---|---|---|
| Rental (one tool, one member, two dates) | `Rental`, `RentalService` | "booking", "hire" |
| Pickup window | `PickupWindow` | "appointment" |
| Return (the member brings the tool back) | `ToolReturn` | "drop-off" |
| Cancel a rental | cancel (`POST /rentals/cancel`) | "delete" a rental |

## Inventory

| Business | Code | Avoid / note |
|---|---|---|
| Tool (one physical item, with its own number) | `Tool` | "equipment" |
| Rack (tools ready to rent) | `Rack`, `RackSlot` | "shelf" |
| Maintenance (a tool off the rack for repair) | `MaintenanceJob`, `MaintenanceSchedule` | "return" (a return ends a rental) |

## Membership

| Business | Code | Avoid / note |
|---|---|---|
| Member card | `MemberCard` | "club card" |
| Member points | `MemberPoints` | "credits" |
| Free rental day | `FreeDay` | "coupon" (coupons are marketing) |

## Pitfalls

| In the code | Means | Why |
|---|---|---|
| `Maintenence` | maintenance job table | historic typo |
