---
aliases: [Inventory, Maintenance]
---

# Tool rack and maintenance

Tools wait on the rack between rentals; the maintenance schedule takes a tool off the rack for repair.

## Entry symbols

Backend: `MaintenanceSchedule`, `Rack`, `Tool`.

## Interactions

- **Rentals** ([rentals.md](rentals.md)): a tool in maintenance blocks new rentals (`tool_unavailable`).
