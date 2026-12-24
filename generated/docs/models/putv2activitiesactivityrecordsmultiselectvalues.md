# PutV2ActivitiesActivityRecordsMultiselectValues

How to write values to multiselect attributes when an existing resource is updated. `replace` (the default) creates or deletes values as necessary to match the list of supplied values. `add` creates the supplied values that do not already exist and keeps all existing values. With `add`, an empty list does not remove values. Both options give the same result when a new resource is created.

## Example Usage

```python
from attio.models import PutV2ActivitiesActivityRecordsMultiselectValues
value: PutV2ActivitiesActivityRecordsMultiselectValues = "replace"
```


## Values

- `"replace"`
- `"add"`
