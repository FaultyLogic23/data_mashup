# Computational Management of Data

A group project for the Computational Management of Data course at the University of Bologna (DHDK, 2026).

The software loads bibliographic data from two source formats (CSV and JSON) and stores them in two different databases : a graph database (Blazegraph) and a relational database (SQLite), and lets you query both through a
single Python interface.

**Team** : Samuele, Alpamys, Gaurav, Mayank

## What it does

1. Reads a CSV of citations and uploads it, as RDF triples, into Blazegraph.
2. Reads a JSON of bibliographic metadata and stores it in a SQLite database.
3. Provides query handlers that return data from each database as pandas DataFrames.
4. Provides an engine (`FullQueryEngine`) that combines both databases and returns Python objects, including four queries that span both databases.

## Project structure
1. README.md
2. requirements.txt
3. impl.py
4. test.py
5. exemplar_execution.py
6. data: 
     dh_citations.csv
     dh_metadata.json

## Course

Computational Management of Data, Digital Humanities and Digital Knowledge,
University of Bologna, 2026.
