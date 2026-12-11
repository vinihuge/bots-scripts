#!/bin/bash
DB="$HOME/Library/Group Containers/group.net.whatsapp.WhatsApp.shared/ChatStorage.sqlite"
/usr/bin/sqlite3 -readonly "$DB" "select s.ZPARTNERNAME, datetime(m.ZMESSAGEDATE+978307200,'unixepoch','-3 hours'), replace(m.ZTEXT, char(10), ' [NL] ') from ZWAMESSAGE m join ZWACHATSESSION s on m.ZCHATSESSION=s.Z_PK where m.ZISFROMME=1 and m.ZMESSAGEDATE+978307200 > strftime('%s','now')-900" > /tmp/out-check.txt 2>&1; echo "fim" >> /tmp/out-check.txt
