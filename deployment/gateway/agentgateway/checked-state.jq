$permit[0] as $checked
| select($state.id == $id and $state.status == "created" and
         $state.pid == $checked.pid and ($state.bundle + "/config.json") == $checked.oci)
| $checked.oci
