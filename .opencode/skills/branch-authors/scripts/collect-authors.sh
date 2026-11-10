#!/bin/sh
# Печатает уникальных авторов истории + счётчик коммитов.
git log --format='%an <%ae>' | sort | uniq -c | sort -rn
