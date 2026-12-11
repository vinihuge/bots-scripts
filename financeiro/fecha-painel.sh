#!/bin/bash
/usr/bin/osascript -e 'tell application "WhatsApp" to activate' -e 'delay 0.4' -e 'tell application "System Events" to key code 53' -e 'delay 0.2' -e 'tell application "System Events" to key code 53' > /tmp/fecha-painel.txt 2>&1; echo "rc=$?" >> /tmp/fecha-painel.txt
