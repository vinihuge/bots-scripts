#!/bin/bash
DB="$HOME/Library/Group Containers/group.net.whatsapp.WhatsApp.shared/ChatStorage.sqlite"
/usr/bin/sqlite3 -readonly "$DB" "select ZPARTNERNAME, ZCONTACTJID from ZWACHATSESSION where ZPARTNERNAME like '%teste financeiro%'" > /tmp/grupo-teste.txt 2>&1
cat /tmp/grupo-teste.txt
