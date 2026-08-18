#!/bin/bash
set -e
echo "=== Verifier ==="
apt-get update -qq
apt-get install -y -qq python3 python3-pip curl > /dev/null
pip3 install --break-system-packages -q pyyaml requests flask pytest pytest-json-ctrf

# Find test file
TEST_FILE=""
for loc in /app/tests/test_outputs.py /tests/test_outputs.py ./tests/test_outputs.py /app/environment/test_outputs.py; do
  if [ -f "$loc" ]; then
    TEST_FILE="$loc"
    break
  fi
done

if [ -z "$TEST_FILE" ]; then
  echo "No test file found, searching..."
  find /app -name test_outputs.py 2>/dev/null | head -5
  find / -type f -name test_outputs.py 2>/dev/null | head -5
  exit 1
fi

echo "Running $TEST_FILE"
pytest --ctrf /logs/verifier/ctrf.json "$TEST_FILE" -rA -v

if [ $? -eq 0 ]; then
  echo 1 > /logs/verifier/reward.txt
  echo "PASS"
else
  echo 0 > /logs/verifier/reward.txt
  echo "FAIL"
fi
