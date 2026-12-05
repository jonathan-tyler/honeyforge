select(length == 1 and (.[0] | type == "array" and length == 1))
| .[0][0] | select(.Id == $id)
| .OCIConfigPath
| select(type == "string" and startswith("/") and endswith("/" + $id + "/userdata/config.json"))
