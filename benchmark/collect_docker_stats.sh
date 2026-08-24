#!/bin/bash
OUTPUT=$1
SKIP_FIRST=2
echo "timestamp,container,cpu_percent,mem_usage,mem_percent" > "$OUTPUT"
COUNT=0
while true; do
  COUNT=$((COUNT + 1))
  TS=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
  docker stats --no-stream --format "{{.Name}},{{.CPUPerc}},{{.MemUsage}},{{.MemPerc}}" | \
    while IFS=',' read -r name cpu mem perc; do
      if [ "$COUNT" -le "$SKIP_FIRST" ]; then
        continue
      fi
      echo "$TS,$name,$cpu,$mem,$perc"
    done >> "$OUTPUT"
  sleep 5
done