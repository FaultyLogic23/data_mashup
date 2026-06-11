# it handles the relational result --> read sql data, data frame change
from pandas import DataFrame, read_sql, read_csv, json_normalize, concat
# opens the sql lite
from sqlite3 import connect
# build triples or triple graph that need to store in blazegraph
from rdflib import Graph, URIRef, Literal, RDF
# its for naming the rdfs--> like the relation and the entiity
from rdflib.namespace import Namespace
# it upload triples
from SPARQLWrapper import SPARQLWrapper, POST
# runs read queries
import sparql_dataframe

import json

MY = Namespace("https://github.com/yourname/project/") # <-- Namespace for rdf label in graphdatabase

#***************************************************************************************

# here the code of the modeled classes---> simple oops concept of python
class IdentifiableEntity:
    def __init__(self, id):
        self.id = id            # a list of strings, e.g. ["omid:br/06...", "doi:..."]
    def getIds(self):
        return self.id

class BibliographicEntity(IdentifiableEntity):
    def __init__(self, id, title, authors, publication_date, venue):
        self.title = title
        self.authors = authors            # list[string]
        self.publication_date = publication_date
        self.venue = venue
        super().__init__(id)              # pass id up to the parent
    def getTitle(self): return self.title
    def getAuthors(self): return self.authors
    def getPublicationDate(self): return self.publication_date
    def getVenue(self): return self.venue

class Citation(IdentifiableEntity):
    def __init__(self, id, creation, timespan, citing_entity, cited_entity):
        self.creation = creation
        self.timespan = timespan
        self.citing_entity = citing_entity   # a BibliographicEntity object
        self.cited_entity = cited_entity     # a BibliographicEntity object
        super().__init__(id)
    def getCreation(self): return self.creation
    def getTimespan(self): return self.timespan
    def getCitingEntity(self): return self.citing_entity
    def getCitedEntity(self): return self.cited_entity

class AuthorSelfCitation(Citation):
    pass        # no new attributes; inherits everything from Citation

class JournalSelfCitation(Citation):
    pass

#**********************************************************************************************
# this is the handler use for to the make connection for upload and query
class Handler:
    def __init__(self):
        # README says: start empty
        self.dbPathOrUrl = ""          
    def getDbPathOrUrl(self):
        return self.dbPathOrUrl
    def setDbPathOrUrl(self, pathOrUrl):
        if isinstance(pathOrUrl, str) and pathOrUrl != "":
            self.dbPathOrUrl = pathOrUrl
            return True
        return False                   # test checks this returns a bool

class UploadHandler(Handler):
    def __init__(self):
        super().__init__()
    def pushDataToDb(self, path):
        pass                           # real work happens in subclasses

class QueryHandler(Handler):
    def __init__(self):
        super().__init__()
    def getById(self, id):
        pass                           # overridden in subclasses

#***************************************************************************************************
# this function basically take data from the json file and form the table format for three diff table because some of the field contain multiple and some contain signle value in the json data....and with the internal id you can trace back
# JSON → relational
class BibliographicEntityUploadHandler(UploadHandler):
    #simply psuh data in the data base... this path is for the json file
    def pushDataToDb(self, path):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)        # list of dicts
    #three list for different table we will upload on the data base entites= contain all the single value whereas ids and authors are multiple value can trace back with internal id 
        entities, ids, authors = [], [], []
        #enumerate function basically for i as indes and rec for accessing the data
        for i, rec in enumerate(data):
            # this is the internal id we are creating for connecting the author and id  
            internal_id = "be-" + str(i)
            entities.append({
                "internalId": internal_id,
                "title": rec.get("title", ""),
                "publication_date": rec.get("pub_date", ""),
                "venue": rec.get("venue") or ""    # venue can be null
            })
            # this will create a list of dic of all id with internal id of every entity/dic in the main table ( you can track back)
            for single_id in rec.get("id", []):
                ids.append({"internalId": internal_id, "id": single_id})
            # this will create a list of dic of all id with author of every entity/dic in the main table ( you can track back)
            for author in rec.get("author", []):
                authors.append({"internalId": internal_id, "author": author})
        # this line of code will change the list of dic into the table that we can store into the database
        entities_df = DataFrame(entities)
        ids_df      = DataFrame(ids)
        authors_df  = DataFrame(authors)

        with connect(self.getDbPathOrUrl()) as con:
            # replace will delete the old table if it exist
            # index value false will not allow to index all the row of the table 
            entities_df.to_sql("BibEntity", con, if_exists="replace", index=False)
            ids_df.to_sql("Identifier", con, if_exists="replace", index=False)
            authors_df.to_sql("Author", con, if_exists="replace", index=False)
        return True
    
#*********************************************************************************************************************
# SQL → DataFrame
# this is the class for the query handler--> it consist the function for quering the entity on the basis of different requirement
# conditionis on the title, venue, date, title, author
# it is simple make an object, then we can just call the funtion and query
class BibliographicEntityQueryHandler(QueryHandler):
# this is the  generak method we will extent the other funtion on the basis of it
    def _run(self, where="", filter_values=None):
        # filter value is the string that we pas for quall or similar to get from the different rows
        # query we write
        # Group_concat(author,';'): it will concatenate the author on the basis of the internal id--> basically grorp by on internal id and then author name in one cell speerated by ;.
        # Group_concat(id,';'): it will concatenate the id on the basis of the internal id--> basically grorp by on internal id and then author name in one cell speerated by ;.
        # Left join is for taking all row of left side and take all right side matched with it....also row is merge of all table
        base = """
            SELECT b.internalId, b.title, b.publication_date, b.venue,
                   a.authors, i.ids
            FROM BibEntity b
            LEFT JOIN (
                SELECT internalId, GROUP_CONCAT(author, '; ') AS authors
                FROM Author GROUP BY internalId
            ) a ON a.internalId = b.internalId
            LEFT JOIN (
                SELECT internalId, GROUP_CONCAT(id, '; ') AS ids
                FROM Identifier GROUP BY internalId
            ) i ON i.internalId = b.internalId
        """
        # make the query with "Where" for condition for applying condition on baisis of different function accessing it 
        query = base + " " + where
        # conn just make the connection with the database
        with connect(self.getDbPathOrUrl()) as con:   # <-- the connection
            # here con is connection , query is query that we make, and params are the param
            # params here is just a parameter like params={"pattern": "%" + title + "%"}--> here you saying that pattern in query would be in that sequence
            # params will fill parameter in where clause
            df = read_sql(query, con, params=filter_values or {})
        return df
    
    def getAllBibliographicEntities(self):
        # code will be same as like in its parent class
        return self._run()
    
    def getBibliographicEntitiesWithTitle(self, title):
        # here is the where clause is for the the quering on the basis of the title 
        # not equall to but atleast similar to 
        # here b.title should have :pattern which is defined in the second paramenter--> pattern: % title % (this define atleaast contain that)
        return self._run("WHERE b.title LIKE :pattern", {"pattern": "%" + title + "%"})
    
    def getBibliographicEntitiesWithVenue(self, venue):
        # on venue
        # filter through pattern in venue
        return self._run("WHERE b.venue LIKE :pattern", {"pattern": "%" + venue + "%"})
    
    def getBibliographicEntitiesWithAuthor(self, author):
        # here the problem is our main joint table has many author name in one cell
        # so what we will do it go on author table apply filter there then use IN --> in will take all row that match with internal id of author internal id found after filter
        # SELECT internalId FROM Author WHERE author LIKE :p -->  select internal id of the Author table that match with the pattern of author name
        # then WHERE b.internalId IN --> will simple match and get all row match with that filter
        # '\' --> use for to joining the muliple line string --> basically line break but in same string
        where = "WHERE b.internalId IN " \
                "(SELECT internalId FROM Author WHERE author LIKE :pattern)"
        return self._run(where, {"pattern": "%" + author + "%"})
    
    # some doubt in below function
    
    def getBibliographicEntitiesWithinPublicationDate(self, start_date, end_date):
        # we make this for making string greater then or lower then the date provided by user
        clauses, params = [], {}
        # clauses is a list [] that will [b.publication_date >= :start, b.publication_date <= :end] after the implementation of if 
        # params will contain dic {star: start_date, end: end_date}
        if start_date is not None and start_date != "":
            clauses.append("b.publication_date >= :start")
            params["start"] = start_date
        if end_date is not None and end_date != "":
            clauses.append("b.publication_date <= :end")
            params["end"] = end_date
        # join will join the both entites of clauses and make b.publication_date >= :start AND b.publication_date <= :end for where clause
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        return self._run(where, params)
    
    def getById(self, id):
        # here the problem is our main joint table has many id in one cell
        # so what we will do it go on identifier table apply filter there then use IN --> IN will take all row that match with internal id of identifier table from biblographic table 
        # SELECT internalId FROM Author WHERE author LIKE :p -->  select internal id of the Author table that match with the pattern of author name
        # then WHERE b.internalId IN --> will simple match and get all row match with that filter
        # '\' --> use for to joining the muliple line string --> basically line break but in same string
        where = "WHERE b.internalId IN " \
                "(SELECT internalId FROM Identifier WHERE id = :p)"
        return self._run(where, {"p": id})
    

#************************************************************************************************************************
#CSV → graph/Blazegraph
# this method is use for to upload the csv data to graph then in blazegraph ( query by sparql)
class CitationUploadHandler(UploadHandler):

    def pushDataToDb(self, path):
        # read the CSV file into a DataFrame 
        df = read_csv(path, keep_default_na=False, dtype=str)

        # build an in-memory graph of triples 
        g = Graph()
        for _, row in df.iterrows():
            subject = MY["citation/" + row["oci"]]      # this citation's unique URI for every row or subject (first row)

            #  the type triple: pick the class from the self-citation flags (all are atleast citation but for author and journal we have to check, it can be both )
            # every row is a citation -> always give it the base type
            g.add((subject, RDF.type, MY["Citation"]))

            # then add the special labels independently (separate ifs, not elif)
            # if some citation is authore self-citation it can be journal self-citation thats why we use if
            if row["author_sc"] == "yes":
                g.add((subject, RDF.type, MY["AuthorSelfCitation"]))
            if row["journal_sc"] == "yes":
                g.add((subject, RDF.type, MY["JournalSelfCitation"]))

            # 2b. the DATA triples: one per piece of information
            g.add((subject, MY["oci"],             Literal(row["oci"])))
            g.add((subject, MY["hasCitingEntity"], Literal(row["citing"])))
            g.add((subject, MY["hasCitedEntity"],  Literal(row["cited"])))
            g.add((subject, MY["creation"],        Literal(row["creation"])))
            g.add((subject, MY["timespan"],        Literal(row["timespan"])))

        # --- 3. upload the whole graph to Blazegraph, in batches ---
        store = SPARQLWrapper(self.getDbPathOrUrl())
        store.setMethod(POST)
        # it will organize all the graph into the N-triple format
        # <http://example.org/citation/001> <http://example.org/hasCitingEntity> "omid:A" .
        nt = g.serialize(format="nt")                   # all triples -> text
        # it will return list of the triple--> break then via new line--> but the problem is last triple will be empty stringc'' --> only because in the graph have one next line after the last triple
        # so for removing that we use strip it will remove empty string at last--> at last element of the list
        lines = [ln for ln in nt.split("\n") if ln.strip()]
        # one time 500 
        # for start in range(0, len(lines), batch):
        batch = 500
        # lets if we have 4 triple in the list then it will go only for the 0--> that mean it will run for remaining section also
        for start in range(0, len(lines), batch):
            # joining the all element of list with the '/n'--> so it will arrange and joing with the new line
            #    [
            #         "triple1 .",
            #         "triple2 .",
            #         "triple3 ."
            #     ]

            chunk = "\n".join(lines[start:start + batch])

            # "triple1 .\ntriple2 .\ntriple3 ."

            store.setQuery("INSERT DATA { " + chunk + " }")
            store.query()

        return True
    
#****************************************************************************************************************************
# SPARQL → DataFrame
class CitationQueryHandler(QueryHandler):

    def getAllCitations(self):
        # we use my:citation not ?type(its a variable)--> becuase if you imagine its graph it will count twwice or three times for one single node or row because it have three type : author, citation, journal but we want single node only in oour data for query
        query = """
            PREFIX my: <https://github.com/yourname/project/>
            SELECT ?oci ?citing ?cited ?creation ?timespan
            WHERE {
                ?c a my:Citation ;
                my:oci ?oci ;
                my:hasCitingEntity ?citing ;
                my:hasCitedEntity ?cited ;
                my:creation ?creation ;
                my:timespan ?timespan .
            }
        """
        return sparql_dataframe.get(self.getDbPathOrUrl(), query, True)

#*******************************************************************************************************************************



    


        



    