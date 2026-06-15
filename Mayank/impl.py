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

# for regular expression and its funtion for chnaging ISO in duration days
import re          

import json

MY = Namespace("https://github.com/yourname/project/") # <-- Namespace for rdf label in graphdatabase

def _duration_to_days(dur):
    # "P2Y0M16D" is not empty -> skip
    # change :( if not dur: )to
    if not isinstance(dur, str) or dur == "":                 
        return None
    sign = 1
    # d = "P2Y0M16D"
    d = dur 
    # if no leading "-" -> skip                     
    if d.startswith("-"):        
        sign = -1
        d = d[1:]    
    # it starts with "P" → skip              
    if not d.startswith("P"):    
        return None

    # ↓↓↓ re's FIRST job: match the pattern and capture numbers
    m = re.fullmatch(r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)D)?", d)

    if not m:                    # if it didn't match, m is None → bail
        return None

    # ↓↓↓ re's SECOND job: hand back the captured numbers
    years  = int(m.group(1) or 0)   # m.group(1) = "2"
    months = int(m.group(2) or 0)   # m.group(2) = "0"
    days   = int(m.group(3) or 0)   # m.group(3) = "16"
    return sign * (years * 365 + months * 30 + days)   # 2*365 + 0 + 16 = 746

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

        # the method can be called more than once (one or more files), so the new
        # internal ids must continue from where the previous upload stopped
        offset = 0
        with connect(self.getDbPathOrUrl()) as con:
            try:
                # count the number of row and then rename it as n, then give the column the name and the get the column with namme 'n' -> first entry is the no of row
                offset = read_sql("SELECT COUNT(*) AS n FROM BibEntity", con)["n"][0]
            except Exception:
                offset = 0      # first upload: the table does not exist yet

        #enumerate function basically for i as indes and rec for accessing the data
        for i, rec in enumerate(data):
            # this is the internal id we are creating for connecting the author and id  
            # internal_id = "be-" + str(i)

            # this is the internal id we are creating for connecting the author and id  
            internal_id = "be-" + str(offset + i)

            entities.append({
                "internalId": internal_id,
                "title": rec.get("title", ""),
                # "publication_date": rec.get("pub_date", ""),
                # missing date -> NULL (None), not "": in SQL a comparison with
                # NULL is never true, so dateless entities stay out of date filters;
                # "" instead sorts before every date and wrongly passed '<= end'
                "publication_date": rec.get("pub_date") or None,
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
            # entities_df.to_sql("BibEntity", con, if_exists="replace", index=False)
            # ids_df.to_sql("Identifier", con, if_exists="replace", index=False)
            # authors_df.to_sql("Author", con, if_exists="replace", index=False)

            # replace will delete the old table if it exist
            # index value false will not allow to index all the row of the table 
            # append (not replace): the README says one can push several files,
            # so a second call must ADD data instead of deleting the previous one

            entities_df.to_sql("BibEntity", con, if_exists="append", index=False)
            ids_df.to_sql("Identifier", con, if_exists="append", index=False)
            authors_df.to_sql("Author", con, if_exists="append", index=False)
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
        # its not self closing idk why it gets self close but shown error
        with connect(self.getDbPathOrUrl()) as con:   # <-- the connection
            # here con is connection , query is query that we make, and params are the param
            # params here is just a parameter like params={"pattern": "%" + title + "%"}--> here you saying that pattern in query would be in that sequence
            # params will fill parameter in where clause
            df = read_sql(query, con, params=filter_values or {})
        return df
        # then i tried explicitly closed it
        # con = connect(self.getDbPathOrUrl())
        # try:
        #     df = read_sql(query, con, params=filter_values or {})
        # finally:
        #     con.close()
        # return df
    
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

    # we reused it at the top of every query
    _PREFIX = "PREFIX my: <https://github.com/yourname/project/>"

    def getAllCitations(self):
        # we use my:citation not ?type(its a variable)--> becuase if you imagine its graph it will count twice or three times for one single node or row because it have three type : author, citation, journal but we want single node only in oour data for query
        query = self._PREFIX + """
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
    
    def getAllAuthorSelfCitations(self):
        query = self._PREFIX + """
            SELECT ?oci ?citing ?cited ?creation ?timespan
            WHERE {
                ?c a my:AuthorSelfCitation ;
                   my:oci ?oci ;
                   my:hasCitingEntity ?citing ;
                   my:hasCitedEntity ?cited ;
                   my:creation ?creation ;
                   my:timespan ?timespan .
            }
        """
        return sparql_dataframe.get(self.getDbPathOrUrl(), query, True)
    
    def getAllJournalSelfCitations(self):
        query = self._PREFIX + """
            SELECT ?oci ?citing ?cited ?creation ?timespan
            WHERE {
                ?c a my:JournalSelfCitation ;
                   my:oci ?oci ;
                   my:hasCitingEntity ?citing ;
                   my:hasCitedEntity ?cited ;
                   my:creation ?creation ;
                   my:timespan ?timespan .
            }
        """
        return sparql_dataframe.get(self.getDbPathOrUrl(), query, True)

    
    def getCitationsWithinDate(self, start_date=None, end_date=None):
        # build the FILTER only for the bounds that were actually given
        conditions = []
        if start_date:
            conditions.append('?creation >= "%s"' % start_date)
        if end_date:
            conditions.append('?creation <= "%s"' % end_date)
        filter_clause = ""
        if conditions:
            # an empty creation ("") sorts before every real date, so it would
            # wrongly satisfy '<= end'; exclude it whenever a bound is applied
            conditions.append('?creation != ""')
            filter_clause = "FILTER(" + " && ".join(conditions) + ")"
        # here %s is simple replaced by %filterclause
        # filter clause is already in double quote or string form so its not need '' in filater filter_clause
        # %s not need "" it depends on if text then yes if number or variabke NO
        query = self._PREFIX + """
            SELECT ?oci ?citing ?cited ?creation ?timespan
            WHERE {
                ?c a my:Citation ;
                   my:oci ?oci ;
                   my:hasCitingEntity ?citing ;
                   my:hasCitedEntity ?cited ;
                   my:creation ?creation ;
                   my:timespan ?timespan .
                %s
            }
        """ % filter_clause
        return sparql_dataframe.get(self.getDbPathOrUrl(), query, True)
    
    def getById(self, id):
        query = self._PREFIX + """
            SELECT ?oci ?citing ?cited ?creation ?timespan
            WHERE {
                ?c a my:Citation ;
                   my:oci ?oci ;
                   my:hasCitingEntity ?citing ;
                   my:hasCitedEntity ?cited ;
                   my:creation ?creation ;
                   my:timespan ?timespan .
                FILTER(?oci = "%s")
            }
        """ % id
        return sparql_dataframe.get(self.getDbPathOrUrl(), query, True)
    
    # i have doubt in this
    # need to implement time span function
    
    def getCitationsWithinTimespan(self, min_timespan=None, max_timespan=None):
        # the timespan can't be range-filtered as a string, so filter in pandas
        # it will copy the rows so no chnage in the real database ( just for safe side )
        df = self.getAllCitations().copy()
        # it will apply the function fo the on the column name with the timespan and change it to the duration if days
        df["_days"] = df["timespan"].apply(_duration_to_days)
        # it will just keep the rows which have the true value or not null value
        result = df[df["_days"].notna()]          # drop rows with no timespan
        # it will basically convert the min and max timespan (ISO) to the number of days so the min and max will be in number of days
        # doubt--> user will pass min and max time span in ISO format. ==> need to check the test file
        min_days = _duration_to_days(min_timespan) if min_timespan else None
        max_days = _duration_to_days(max_timespan) if max_timespan else None
        # it will filter the result according to the min days and max days 
        if min_days is not None:
            result = result[result["_days"] >= min_days]
        if max_days is not None:
            result = result[result["_days"] <= max_days]

        # and finally the extra column that we made by name of days will be drop and final result will be return

        return result.drop(columns=["_days"])     # hide the helper column

#*******************************************************************************************************************************

# here the prooblem is now we hae the bib and cita data but we want everthign in the object of the both of the entity 
# just like in citation case it have citing and cited but we dont want the id but we want it like it guve us the bib object at tha row (we have verify it)

class BasicQueryEngine:
    # this funtion is just for making the handler object  for each of the class to talk the database of the both tyoe
    def __init__(self):
        # The engine does NOT talk to a database itself.
        # It holds the handlers that do, and delegates every query to them.
        # it starts with none, you usually put one of each, but it's a list precisely so it can hold several — to support more than one database of the same kind.
        # for more than one database of same kind it will first ask for result then merge them
        # Imagine you had your citations split across two separate graph databases. You'd add two citation handlers
        self.citationQuery = []             # list of CitationQueryHandler objects
        self.bibliographicEntityQuery = []  # list of BibliographicEntityQueryHandler objects

    # ---------------- handler management ----------------
    # These just fill or empty the two lists. Each returns a bool (the test checks that).

    def cleanCitationHandlers(self):
        self.citationQuery = []
        return True

    def cleanBibliographicEntityHandlers(self):
        self.bibliographicEntityQuery = []
        return True
    
    # basicallly we will make the object of the basicquery or full query then we call the below function and pass the handler accroding to we want (citation or biblo)

    def addCitationHandler(self, handler):
        self.citationQuery.append(handler)
        return True

    def addBibliographicEntityHandler(self, handler):
        self.bibliographicEntityQuery.append(handler)
        return True

    # ---------------- internal helpers ----------------
    
    def _split(self, value):
        # The SQL GROUP_CONCAT gives us authors/ids as one "a; b; c" string,
        # or NULL (-> pandas NaN, a float) when there are none. Turn both into a list.
        if value is None or isinstance(value, float) or value == "":
            return []
        return value.split("; ")
    
    #  it will convert all the biblo row to biblo entity or object
    def _rowToBibEntity(self, row):
        # Turn ONE DataFrame row into a BibliographicEntity object.
        return BibliographicEntity(
            id=self._split(row["ids"]),
            title=row["title"],
            authors=self._split(row["authors"]),
            # publication_date=row["publication_date"],
            publication_date=row["publication_date"] if isinstance(row["publication_date"], str) else "",
            venue=row["venue"])
    
    # this will find the biblo entity with id => it will check every handler (not know which consist that but one id exist in whole db) one by one nd when it will find the that entity with the if it will end 
    def _findBibEntityById(self, id):
        # Ask each bibliographic handler for this id; return the first match as an object.
        for handler in self.bibliographicEntityQuery:
            df = handler.getById(id)
            if df is not None and len(df) > 0:
                return self._rowToBibEntity(df.iloc[0])
        return None

    # it will convert all the citation row in the citation object or entity
    def _rowToCitation(self, row, cls=Citation, resolve=False):
        # Turn ONE citation row into a Citation (or AuthorSelfCitation / JournalSelfCitation).
        # author or journ self citation will be decided by cls parament that we have to pass
        # citing/cited are stored as omids; the actual papers live in the RELATIONAL db.
        # resolve=False -> keep a lightweight entity with just the id (fast). ==> it means only id will be there and no remaining entity but have with the format
        # resolve=True  -> look the full paper up in the relational db (slower, richer).
        citing = self._findBibEntityById(row["citing"]) if resolve else None
        cited  = self._findBibEntityById(row["cited"])  if resolve else None
        if citing is None:
            citing = BibliographicEntity([row["citing"]], "", [], "", "")
        if cited is None:
            cited = BibliographicEntity([row["cited"]], "", [], "", "")

        # pandas: the model says creation/timespan are strings, so use "" instead
        creation = row["creation"] if isinstance(row["creation"], str) else ""
        timespan = row["timespan"] if isinstance(row["timespan"], str) else ""
        return cls(
            id=[row["oci"]],
            # creation=row["creation"],
            # timespan=row["timespan"],
            creation=creation,
            timespan=timespan,
            citing_entity=citing,
            cited_entity=cited)

    # ---------------- bibliographic-entity queries (relational side) ----------------
    # Every one follows the SAME shape: loop handlers -> get DataFrame -> rows -> objects.
    # it will get all the biblo in the entity or object for of list
    # very important here:-> let suppose you have the two handler for the biblo then your for loop will go for the both loop and then put everything in the result (append)
    # that is like you have two handler of same type either tables or graphs--> that ae connected with the databasePath so you have access to diff database all bases of the path you have
    # then you query both according to requirement and then merge them by result.append
    def getAllBibliographicEntities(self):
        result = []
        # this biblioEntityQuery with for is the list of the biblographic handler in he intit
        for handler in self.bibliographicEntityQuery:
            df = handler.getAllBibliographicEntities()
            for _, row in df.iterrows():
                result.append(self._rowToBibEntity(row))
        return result
    
    # similary this will also change the all with required titly to the object of the biblo
    def getBibliographicEntitiesWithTitle(self, title):
        result = []
        for handler in self.bibliographicEntityQuery:
            df = handler.getBibliographicEntitiesWithTitle(title)
            for _, row in df.iterrows():
                result.append(self._rowToBibEntity(row))
        return result

    def getBibliographicEntitiesWithAuthor(self, author):
        result = []
        for handler in self.bibliographicEntityQuery:
            df = handler.getBibliographicEntitiesWithAuthor(author)
            for _, row in df.iterrows():
                result.append(self._rowToBibEntity(row))
        return result

    # Note: named to match the TEST (line 130), not the UML ("...WithinDate").
    def getBibliographicEntitiesWithinPublicationDate(self, start_date, end_date):
        result = []
        for handler in self.bibliographicEntityQuery:
            df = handler.getBibliographicEntitiesWithinPublicationDate(start_date, end_date)
            for _, row in df.iterrows():
                result.append(self._rowToBibEntity(row))
        return result

    # the UML diagram calls this method getBibliographicEntitiesWithinDate,
    # so it is defined too (it simply reuses the method above)
    def getBibliographicEntitiesWithinDate(self, start_date, end_date):
        return self.getBibliographicEntitiesWithinPublicationDate(start_date, end_date)
    
    def getBibliographicEntitiesWithVenue(self, venue):
        result = []
        for handler in self.bibliographicEntityQuery:
            df = handler.getBibliographicEntitiesWithVenue(venue)
            for _, row in df.iterrows():
                result.append(self._rowToBibEntity(row))
        return result

    # ---------------- citation queries (graph side) ----------------
    # Same shape, but the class to build changes (Citation / AuthorSelfCitation / JournalSelfCitation).

    def getAllCitations(self):
        result = []
        for handler in self.citationQuery:
            df = handler.getAllCitations()
            for _, row in df.iterrows():
                result.append(self._rowToCitation(row, Citation))
        return result

    def getAllAuthorSelfCitations(self):
        result = []
        for handler in self.citationQuery:
            df = handler.getAllAuthorSelfCitations()
            for _, row in df.iterrows():
                result.append(self._rowToCitation(row, AuthorSelfCitation))
        return result

    def getAllJournalSelfCitations(self):
        result = []
        for handler in self.citationQuery:
            df = handler.getAllJournalSelfCitations()
            for _, row in df.iterrows():
                result.append(self._rowToCitation(row, JournalSelfCitation))
        return result

    def getCitationsWithinTimespan(self, min_timespan, max_timespan):
        result = []
        for handler in self.citationQuery:
            df = handler.getCitationsWithinTimespan(min_timespan, max_timespan)
            for _, row in df.iterrows():
                result.append(self._rowToCitation(row, Citation))
        return result

    def getCitationsWithinDate(self, start_date, end_date):
        result = []
        for handler in self.citationQuery:
            df = handler.getCitationsWithinDate(start_date, end_date)
            for _, row in df.iterrows():
                result.append(self._rowToCitation(row, Citation))
        return result

    # ---------------- lookup by id ----------------

    def getEntityById(self, id):
        # An id could belong to a bibliographic entity OR a citation. Try bib first.
        bib = self._findBibEntityById(id)
        if bib is not None:
            return bib
        # then try the citation handlers (id = the OCI)
        # this for is here -> we dont know which of the handler consist this id -> so at point we got the id at some handler we will stop and not chech for other (return at time when we got our row of the ud we want)
        for handler in self.citationQuery:
            df = handler.getById(id)
            if df is not None and len(df) > 0:
                # resolve=True so the single returned citation has full citing/cited papers
                # df will atmost consist one element so the element or object at location 0 will be the answer
                return self._rowToCitation(df.iloc[0], Citation, resolve=True)
        return None   # README: return None when nothing matches
    

#*****************************************************************************************************************************



# this is the full query engine--> it extends the basic one with the four "mashup"
# queries that need BOTH databases at the same time (citations from the graph db,
# titles/authors/venues of the papers from the relational db)
class FullQueryEngine(BasicQueryEngine):
 
    # ---------------- internal helpers ----------------
 
    def _idsOfBibEntities(self, df_rows):
        # collect every identifier (omid/doi/...) of the entities in a result DataFrame
        ids = set()
        for _, row in df_rows.iterrows():
            ids.update(self._split(row["ids"]))
        return ids
 
    def _idsWithAuthor(self, author_name):
        # all ids of the papers having at least one author matching the name
        ids = set()
        for handler in self.bibliographicEntityQuery:
            ids |= self._idsOfBibEntities(handler.getBibliographicEntitiesWithAuthor(author_name))
        return ids
 
    def _idsWithVenue(self, venue_name):
        # all ids of the papers published in a venue matching the value
        ids = set()
        for handler in self.bibliographicEntityQuery:
            ids |= self._idsOfBibEntities(handler.getBibliographicEntitiesWithVenue(venue_name))
        return ids
 
    def _idsWithTitle(self, title, start_date=None, end_date=None):
        # all ids of the papers whose title matches, optionally restricted
        # to a publication-date window (string comparison, like everywhere else)
        ids = set()
        for handler in self.bibliographicEntityQuery:
            df = handler.getBibliographicEntitiesWithTitle(title)
            for _, row in df.iterrows():
                pub = row["publication_date"]
                if start_date or end_date:
                    if not isinstance(pub, str) or pub == "":
                        continue       # no date -> cannot fall in the window
                    if start_date and pub < start_date:
                        continue
                    if end_date and pub > end_date:
                        continue
                ids.update(self._split(row["ids"]))
        return ids
 
    # ---------------- the four mashup queries ----------------
 
    def getAuthorSelfCitationsByName(self, author_name):
        # an author matching the name must be an author of BOTH citing and cited
        result = []
        name = (author_name or "").lower()
        candidate_ids = self._idsWithAuthor(author_name)   # cheap pre-filter
        for handler in self.citationQuery:
            df = handler.getAllAuthorSelfCitations()
            for _, row in df.iterrows():
                if row["citing"] not in candidate_ids or row["cited"] not in candidate_ids:
                    continue
                citing = self._findBibEntityById(row["citing"])
                cited = self._findBibEntityById(row["cited"])
                if citing is None or cited is None:
                    continue
                # the SAME matching author must appear on both sides
                citing_match = {a for a in citing.getAuthors() if name in a.lower()}
                cited_match = {a for a in cited.getAuthors() if name in a.lower()}
                if citing_match & cited_match:
                    result.append(AuthorSelfCitation(
                        id=[row["oci"]],
                        creation=row["creation"],
                        timespan=row["timespan"],
                        citing_entity=citing,
                        cited_entity=cited))
        return result
 
    def getJournalSelfCitationsByName(self, journal_name):
        # a venue matching the value must be the venue of BOTH citing and cited
        result = []
        name = (journal_name or "").lower()
        candidate_ids = self._idsWithVenue(journal_name)   # cheap pre-filter
        for handler in self.citationQuery:
            df = handler.getAllJournalSelfCitations()
            for _, row in df.iterrows():
                if row["citing"] not in candidate_ids or row["cited"] not in candidate_ids:
                    continue
                citing = self._findBibEntityById(row["citing"])
                cited = self._findBibEntityById(row["cited"])
                if citing is None or cited is None:
                    continue
                citing_venue = citing.getVenue() or ""
                cited_venue = cited.getVenue() or ""
                if name in citing_venue.lower() and name in cited_venue.lower():
                    result.append(JournalSelfCitation(
                        id=[row["oci"]],
                        creation=row["creation"],
                        timespan=row["timespan"],
                        citing_entity=citing,
                        cited_entity=cited))
        return result
 
    def getCitationsOfBibEntityByTitleWithinDate(self, bib_entity_title, min_date, max_date):
        # citations whose CITED entity has a matching title and a publication
        # date inside the given window
        ids = self._idsWithTitle(bib_entity_title, min_date, max_date)
        result = []
        for handler in self.citationQuery:
            df = handler.getAllCitations()
            for _, row in df.iterrows():
                if row["cited"] in ids:
                    result.append(self._rowToCitation(row, Citation, resolve=False))
        return result
 
    def getReferencesOfBibEntityByTitleWithinTimespan(self, bib_entity_title, min_timespan, max_timespan):
        # citations whose CITING entity has a matching title and whose timespan
        # is inside the given window (the handler already filters the timespan)
        ids = self._idsWithTitle(bib_entity_title)
        result = []
        for handler in self.citationQuery:
            df = handler.getCitationsWithinTimespan(min_timespan, max_timespan)
            for _, row in df.iterrows():
                if row["citing"] in ids:
                    result.append(self._rowToCitation(row, Citation, resolve=False))
        return result

    


        



    