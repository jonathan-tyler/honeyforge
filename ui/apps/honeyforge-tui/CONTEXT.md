# Terminal reading

The optional honeyforge terminal app presents a fake-backed attention inbox.
Its reading interactions do not execute items or open their opaque context paths.

## Language

**Selection**:
The item identity currently in focus, retained across observation and layout changes
when still visible. Automatic selection is not a deliberate visit.

**Reading**:
Deliberately opening or navigating an item's details. A deliberate visit records
seen bookkeeping but does not action the item or change its group's importance.

**Hide actioned**:
A reversible presentation filter, not deletion. Hiding the selected item chooses a
visible replacement without recording that replacement as seen.
