# it handles the relational result --> read sql data, data frame change
from pandas import DataFrame, read_sql, read_csv, json_normalize, concat
# build triples or triple graph that need to store in blazegraph
from rdflib import Graph, Literal, RDF 
# its for naming the rdfs--> like the relation and the entiity
from rdflib.namespace import Namespace
# Uploading triples to blazegraph
from SPARQLWrapper import SPARQLWrapper, POST
from sqlite3 import connect
# runs read queries
import sparql_dataframe
# We're going to use RegEx and its functions for changing the ISO in duration days
import re  
# Handling json files        
import json
# This is needed to create the URI which identifies the things in our graph without rewriting them entirely all over again

MY = Namespace("https://github.com/yourname/project/") # <-- Namespace for rdf label in the graph DB

# CSV Part
'''
We need to convert to numbers because it is required by the project -> getCitationsWithinTimespan 
so we are going to use RegEx.
'''

def _duration_to_days(dur):

    '''
    Converts an ISO 8601 duration string (e.g. "P2Y0M16D") into a number of days,
    so timespans can be compared as numbers. Returns None for missing/invalid values
    '''

    if not isinstance(dur, str) and dur != "":
        return None

    # "P2Y0M16D" is not empty -> Skip
    if not dur:                  
        return None
    sign = 1
    # d = "P2Y0M16D"
    d = dur 
    # if no leading "-" -> Skip                     
    if d.startswith("-"):        
        sign = -1
        d = d[1:]    
    # it starts with "P" -> Skip              
    if not d.startswith("P"):    
        return None

    # RegEx FIRST job -> match the pattern and capture numbers
    m = re.fullmatch(r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)D)?", d)

    if not m:                    # if it didn't match, m is None -> bail
        return None

    # RegEx SECOND job -> Hand back the captured numbers
    years  = int(m.group(1) or 0)   # m.group(1) = "2"
    months = int(m.group(2) or 0)   # m.group(2) = "0"
    days   = int(m.group(3) or 0)   # m.group(3) = "16"
    return sign * (years * 365 + months * 30 + days)   # 2*365 + 0 + 16 = 746

# TimeSpan citations implementations

def getCitationsWithinTimespan(self, min_timespan=None, max_timespan=None):
        
        '''
        The timespan can't be range-filtered as a string, so we are going to filter it with pandas,
        not with SPARQL: Timespans are stored as strings, and ISO durations can't be range-compared
        as text.
        '''
        df = self.getAllCitations().copy() # With the copy part we are not going to mutate the source Data Frame

        # it will apply the function fo the on the column name with the timespan and change it to the duration if days
        df["_days"] = df["timespan"].apply(_duration_to_days)

        # it will just keep the rows which have the true value (empty/invalid ones become NaN).
        result = df[df["_days"].notna()] 

        '''
        Then we are going to convert the min and max timespan (ISO) to 
        the number of days so the min and max will be in number of days
        '''

        min_days = _duration_to_days(min_timespan) if min_timespan else None
        max_days = _duration_to_days(max_timespan) if max_timespan else None

        # It will filter the result according to the min days and max days 

        if min_days is not None:
            result = result[result["_days"] >= min_days]
        if max_days is not None:
            result = result[result["_days"] <= max_days]

        # and finally the extra column that we made by name of days will be drop and the final result will be 
        # returned.

        return result.drop(columns=["_days"])     # hide the helper column

#***************************************************************************************

# This represents everything that has one or more identifiers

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

'''
When we are going to merge everything together we need to remember to keep only one class Citation.
'''
'''
This represents a citation identifiable with "creation" and "timespan" (the temporal distance between the two publications),
his attributes are saved within super().__init__(id) and then he gives everything to the parents:
- AuthorSelfCitation
- JournalSelfCitation 
'''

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

# Handler used for make connection, upload and query
'''
It shares the base with every handler
'''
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

'''
Upload handler add pushDataToDb(path) but leave it as is. It is more like a "promise", the real work is 
made by the subclasses (CitationUploadHnadler) - See it from lines 164
'''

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

#************************************************************************************************************************
# CSV → graph/Blazegraph
'''
 Method used to upload the csv data to the blazegraph. Data will be queried by using SPARQL.
 To upload the data to the database in a faster way we used a SPARQL wrapper which makes an HTTP request
 every 500 triple.
'''
class CitationUploadHandler(UploadHandler):

    def pushDataToDb(self, path):
        # Convert the CSV file into a DataFrame 
        df = read_csv(path, keep_default_na=False, dtype=str)

        # Building an in-memory graph of triples 
        g = Graph()
        for _, row in df.iterrows():
            subject = MY["citation/" + row["oci"]] # this is citation's unique URI for every row or subject (first row)

            # The type triple: pick the class from the self-citation flags (all are atleast citation but for author and journal we have to check, it can be both )
            # every row is a citation -> thus it always give the base type
            g.add((subject, RDF.type, MY["Citation"]))

            # then add the special labels independently (separate ifs, not elif)
            # Some citations can be both author self-citation and journal self-citation thats why we use if
            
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

        # Then we upload the whole graph to Blazegraph, in batches 
        store = SPARQLWrapper(self.getDbPathOrUrl())
        store.setMethod(POST)

        # it will organize all the graph into the N-triple format
        # <http://example.org/citation/001> <http://example.org/hasCitingEntity> "omid:A".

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
    

# SPARQL → DataFrame

class CitationQueryHandler(QueryHandler):

    # we reused it at the top of every query
    _PREFIX = "PREFIX my: <https://github.com/yourname/project/>"

    def getAllCitations(self):
        # we use my:citation not ?type(its a variable)--> because if you imagine its graph it will count twice or three times for one single node or row because it have three type : author, citation, journal but we want single node only in oour data for query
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
    
    def getCitationsWithinTimespan(self, min_timespan=None, max_timespan=None):
        df = self.getAllCitations().copy()
        df["_days"] = df["timespan"].apply(_duration_to_days)
        result = df[df["_days"].notna()]
        min_days = _duration_to_days(min_timespan) if min_timespan else None
        max_days = _duration_to_days(max_timespan) if max_timespan else None
        if min_days is not None:
            result = result[result["_days"] >= min_days]
        if max_days is not None:
            result = result[result["_days"] <= max_days]
        return result.drop(columns=["_days"])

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
    
# JSON part, relational DB

class BibliographicEntityUploadHandler(UploadHandler):
    def pushDataToDb(self, path):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)        # list of dicts
        entities, ids, authors = [], [], []
        for i, rec in enumerate(data):  
            internal_id = "be-" + str(i)
            entities.append({
                "internalId": internal_id,
                "title": rec.get("title", ""),
                "publication_date": rec.get("pub_date", ""),
                "venue": rec.get("venue") or ""    # venue can be null
            })
            for single_id in rec.get("id", []):
                ids.append({"internalId": internal_id, "id": single_id})
            for author in rec.get("author", []):
                authors.append({"internalId": internal_id, "author": author})
        entities_df = DataFrame(entities)
        ids_df      = DataFrame(ids)
        authors_df  = DataFrame(authors)

        with connect(self.getDbPathOrUrl()) as con:
            entities_df.to_sql("BibEntity", con, if_exists="replace", index=False)
            ids_df.to_sql("Identifier", con, if_exists="replace", index=False)
            authors_df.to_sql("Author", con, if_exists="replace", index=False)
        return True
    
# SQL → DataFrame

class BibliographicEntityQueryHandler(QueryHandler):
    def _run(self, where="", filter_values=None):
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
        
        query = base + " " + where
       
        with connect(self.getDbPathOrUrl()) as con:   
            df = read_sql(query, con, params=filter_values or {})
        return df
    
    def getAllBibliographicEntities(self):
        return self._run()
    
    def getBibliographicEntitiesWithTitle(self, title):
        return self._run("WHERE b.title LIKE :pattern", {"pattern": "%" + title + "%"})
    
    def getBibliographicEntitiesWithVenue(self, venue):
        return self._run("WHERE b.venue LIKE :pattern", {"pattern": "%" + venue + "%"})
    
    def getBibliographicEntitiesWithAuthor(self, author):
        where = "WHERE b.internalId IN " \
                "(SELECT internalId FROM Author WHERE author LIKE :pattern)"
        return self._run(where, {"pattern": "%" + author + "%"})
    
    def getBibliographicEntitiesWithinPublicationDate(self, start_date, end_date):
        clauses, params = [], {}
        if start_date is not None and start_date != "":
            clauses.append("b.publication_date >= :start")
            params["start"] = start_date
        if end_date is not None and end_date != "":
            clauses.append("b.publication_date <= :end")
            params["end"] = end_date
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        return self._run(where, params)
    
    def getById(self, id):
        where = "WHERE b.internalId IN " \
                "(SELECT internalId FROM Identifier WHERE id = :p)"
        return self._run(where, {"p": id})
    
# Full query engine implementation

class BasicQueryEngine:
    def __init__(self):
        self.citationQuery = []
        self.bibliographicEntityQuery = []

    def addCitationHandler(self, handler):
        self.citationQuery.append(handler)
        return True

    def cleanCitationHandlers(self):
        self.citationQuery = []
        return True

    def addBibliographicEntityHandler(self, handler):
        self.bibliographicEntityQuery.append(handler)
        return True

    def cleanBibliographicEntityHandlers(self):
        self.bibliographicEntityQuery = []
        return True

    # First Method
    def getAllCitations(self):
        result = [] # I need a list to store my results
        handler = self.citationQuery[0] # I take the citations
        df = handler.getAllCitations() # I take the DataFrame
        for _, row in df.iterrows(): # Iterating every row in the table
            citation = Citation( # I create an object from this line
                row["oci"],
                row["creation"],
                row["timespan"],
                row["citing"],
                row["cited"]
            )
            result.append(citation)
        return result

    # Second Method
    def getAllAuthorSelfCitations(self):
        result = []
        handler = self.citationQuery[0]
        df = handler.getAllAuthorSelfCitations()
        for _, row in df.iterrows():
            selfcit = AuthorSelfCitation(
                row["oci"],
                row["creation"],
                row["timespan"],
                row["citing"],
                row["cited"]
            )
            result.append(selfcit)
        return result

    # Third Method
    def getAllJournalSelfCitations(self):
        result = []
        handler = self.citationQuery[0]
        df = handler.getAllJournalSelfCitations()
        for _, row in df.iterrows():
            journcit = JournalSelfCitation(
                row["oci"],
                row["creation"],
                row["timespan"],
                row["citing"],
                row["cited"]
            )
            result.append(journcit)
        return result

    # Fourth Method
    def getAllBibliographicEntities(self):
        result = []
        handler = self.bibliographicEntityQuery[0] # Now we need the relational list
        df = handler.getAllBibliographicEntities()
        for _, row in df.iterrows():
            entity = BibliographicEntity(
                row["ids"],
                row["title"],
                row["authors"],
                row["publication_date"],
                row["venue"]
            )
            result.append(entity)
        return result

    # The following methods receive one argument which they throw to the handler

    # First Method
    def getBibliographicEntitiesWithTitle(self, title):
        result = []
        handler = self.bibliographicEntityQuery[0]
        df = handler.getBibliographicEntitiesWithTitle(title)
        for _, row in df.iterrows():
            entity = BibliographicEntity(
                row["ids"],
                row["title"],
                row["authors"],
                row["publication_date"],
                row["venue"]
            )
            result.append(entity)
        return result

    # Second Method
    def getBibliographicEntitiesWithAuthor(self, author):
        result = []
        handler = self.bibliographicEntityQuery[0]
        df = handler.getBibliographicEntitiesWithAuthor(author)
        for _, row in df.iterrows():
            authentity = BibliographicEntity(
                row["ids"],
                row["title"],
                row["authors"],
                row["publication_date"],
                row["venue"]
            )
            result.append(authentity)
        return result

    # Third Method
    def getBibliographicEntitiesWithVenue(self, venue):
        result = []
        handler = self.bibliographicEntityQuery[0]
        df = handler.getBibliographicEntitiesWithVenue(venue)
        for _, row in df.iterrows():
            venentity = BibliographicEntity(
                row["ids"],
                row["title"],
                row["authors"],
                row["publication_date"],
                row["venue"]
            )
            result.append(venentity)
        return result

    # Fourth Method
    def getBibliographicEntitiesWithinPublicationDate(self, start_date, end_date):
        result = []
        handler = self.bibliographicEntityQuery[0]
        df = handler.getBibliographicEntitiesWithinPublicationDate(start_date, end_date)
        for _, row in df.iterrows():
            pubentity = BibliographicEntity(
                row["ids"],
                row["title"],
                row["authors"],
                row["publication_date"],
                row["venue"]
            )
            result.append(pubentity)
        return result

    # Two methods to retrieve citations in a period of time and in a specific timespan
    def getCitationsWithinTimespan(self, min_timespan, max_timespan):
        result = []
        handler = self.citationQuery[0]
        df = handler.getCitationsWithinTimespan(min_timespan, max_timespan)
        for _, row in df.iterrows():
            timespancit = Citation(
                row["oci"],
                row["creation"],
                row["timespan"],
                row["citing"],
                row["cited"]
            )
            result.append(timespancit)
        return result

    def getCitationsWithinDate(self, start_date, end_date):
        result = []
        handler = self.citationQuery[0]
        df = handler.getCitationsWithinDate(start_date, end_date)
        for _, row in df.iterrows():
            datecit = Citation(
                row["oci"],
                row["creation"],
                row["timespan"],
                row["citing"],
                row["cited"]
            )
            result.append(datecit)
        return result

    # GetById -> I use an id (a doi as an example) to search for a book, citations and so on
    '''
    What i need to know here is that an id can be both an OCI or a book identifier
    therefore i need to query both Databases. The most important part here is to know
    when my dataframe is empty.
    '''
    def getEntityById(self, id):

        # First database -> relational one
        handler_rel = self.bibliographicEntityQuery[0]
        df = handler_rel.getById(id)
        if not df.empty:
            row = df.iloc[0]
            return BibliographicEntity(
                row["ids"],
                row["title"],
                row["authors"],
                row["publication_date"],
                row["venue"]
            )

        # If the first one fail
        handler_graph = self.citationQuery[0]
        df = handler_graph.getById(id)
        if not df.empty:
            row = df.iloc[0]
            return Citation(
                row["oci"],
                row["creation"],
                row["timespan"],
                row["citing"],
                row["cited"]
            )

        # If anything is found
        return None

# Full Query Engine MashUp

class FullQueryEngine(BasicQueryEngine):
    '''
    small helper -> given an omid and a name give me true or false if the author name
    is the same as the one of the entity.
    '''

    def _is_author(self, omid, name):
        handler_rel = self.bibliographicEntityQuery[0]
        df = handler_rel.getById(omid)
        if df.empty: # If entity is not in the relational database
            return False
        authors_str = df.iloc[0]["authors"]
        
        '''
        Group_concat returns none when an entity has no
        authors recorded, therefore it guards against it before calling .split().
        '''

        if authors_str is None:
            return False
        authors_list = authors_str.split("; ") # Need to split where there are separators between authors
        for author in authors_list:
            if name in author:
                return True
        return False

    '''
    getAuthorSelfCitationsByName(name) ->  Start from all author self-citations. For each one, go to the relational database to get the authors of the citing entity and of the cited entity. 
    keep the citation only if name is an author of both.
    '''

    def getAuthorSelfCitationsByName(self, name):
        result = []
        all_self = self.getAllAuthorSelfCitations()
        for citation in all_self:
            citing = citation.getCitingEntity()
            cited = citation.getCitedEntity()
            if self._is_author(citing, name) and self._is_author(cited, name):
                result.append(citation)
        return result 
    '''
    getJournalSelfCitationsByName(name) — Same idea, but for journal self-citations and 
    looking at the venue instead of authors. Start from the journal self-citations; 
    for each, ask the relational database for the venue of citing and cited; 
    keep the ones where name is the venue of both.
    '''
    def _is_venue(self, omid, name):
        handler_rel = self.bibliographicEntityQuery[0]
        df = handler_rel.getById(omid)
        if df.empty:
            return False
        venue = df.iloc[0]["venue"]
        return name in venue

    def getJournalSelfCitationsByName(self, name):
        result = []
        all_journ = self.getAllJournalSelfCitations()
        for citation in all_journ:
            citing = citation.getCitingEntity()
            cited = citation.getCitedEntity()
            if self._is_venue(citing, name) and self._is_venue(cited, name):
                result.append(citation)
        return result  
        
    '''
    getCitationsOfBibEntityByTitleWithinDate(title, start, end), "Who cites the works that have this title, within a date range." 
    Find in the relational database the entities whose title matches, take their omids, and keep the citations whose cited entity 
    is one of those (plus the date filter).
    '''

    # First thing first i take the omid, then i start with the citations already filtered and look
    # "if cited in target_omids". Then i store it.

    def getCitationsOfBibEntityByTitleWithinDate(self, title, start, end):
        entities = self.getBibliographicEntitiesWithTitle(title)
        target_omids = []
        for e in entities:
            for single_id in e.getIds():
                target_omids.append(single_id)

        # Now i need to keep the citations which have the cited with an omid target

        result = []
        citations = self.getCitationsWithinDate(start, end) # dates are already filtered
        for citation in citations:
            cited = citation.getCitedEntity()
            if cited in target_omids:
                result.append(citation)
        return result
    '''
    getReferencesOfBibEntityByTitleWithinTimespan(title, min, max), The mirror image. "What the works with this title cite." 
    Same as above, but we look at the citing side instead of the cited, and filter by timespan instead of by date.
    '''

    def getReferencesOfBibEntityByTitleWithinTimespan(self, title, start, end):
        entities = self.getBibliographicEntitiesWithTitle(title)
        target_omids = []
        for e in entities:
            for single_id in e.getIds():
                target_omids.append(single_id)
        
        result = []
        citations = self.getCitationsWithinTimespan(start, end) 
        for citation in citations:
            citing = citation.getCitingEntity()
            if citing in target_omids:
                result.append(citation)
        return result