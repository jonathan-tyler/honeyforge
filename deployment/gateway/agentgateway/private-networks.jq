if length == 1 and (.[0] | type == "array" and length == 2) then .[0]
else error("missing network inspection") end
| if (map(.id) | sort) == ([$first, $second] | sort) and
     (map(.name) | sort) == [$project + "_excluded", $project + "_routes"] and
     all(.[]; .internal == true and .driver == "bridge" and
         .labels["io.honeyforge.agentgateway.proof"] == $project)
  then map({key: .name, value: .id}) | from_entries
  else error("unexpected private network identity, driver, or exposure") end
