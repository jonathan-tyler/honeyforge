# Attention inbox

Attention inbox records material that needs attention and explicit triage; it does not own workflow execution or assignment authority.

## Language

**Attention inbox**:
The durable collection of entries and groups needing human attention, including
their inspection and triage state. Its presence or state does not grant workflow authority.

**Attention inbox entry**:
One request, notice or reported event recorded in the attention inbox.
Use **entry** in unambiguous local context.

**Attention group**:
Entries associated with one stable group key. The first accepted display label
is retained; different keys identify different groups even when their labels match.

**Publication receipt**:
The stable entry identity and receipt time returned after durable acceptance.
It does not mean the entry was seen, actioned or approved.

**Seen**:
A persistent indication that an entry has been examined, not that its requested
action occurred.

**Actioned**:
A reversible indication that an entry has been handled for attention triage.
It does not grant approval, prove task completion or authorize further work.

**Group importance**:
A high, medium or low attention-ordering preference for a group, initially medium.
It is not a worker scheduling priority or an execution grant.

**Source label**:
Descriptive attribution supplied with an entry, not verified caller identity.
