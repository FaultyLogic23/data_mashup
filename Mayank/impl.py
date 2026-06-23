from pandas import DataFrame, read_sql, read_csv, json_normalize, concat
from sqlite3 import connect
from rdflib import Graph, URIRef, Literal, RDF
from rdflib.namespace import Namespace
from SPARQLWrapper import SPARQLWrapper, POST
import sparql_dataframe
import re          
import json
MY = Namespace("https://github.com/yourname/project/")

def _duration_to_days(dur):
    if not isinstance(dur, str) or dur == "":                 
        return None
    sign = 1
    d = dur                    
    if d.startswith("-"):        
        sign = -1
        d = d[1:]                 
    if not d.startswith("P"):    
        return None

    m = re.fullmatch(r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)D)?", d)

    if not m:                  
        return None

    years  = int(m.group(1) or 0) 
    months = int(m.group(2) or 0)   
    days   = int(m.group(3) or 0)  
    return sign * (years * 365 + months * 30 + days)  


class IdentifiableEntity:
    def __init__(self, id):
        self.id = id        
    def getIds(self):
        return self.id

class BibliographicEntity(IdentifiableEntity):
    def __init__(self, id, title, authors, publication_date, venue):
        self.title = title
        self.authors = authors          
        self.publication_date = publication_date
        self.venue = venue
        super().__init__(id)           
    def getTitle(self): return self.title
    def getAuthors(self): return self.authors
    def getPublicationDate(self): return self.publication_date
    def getVenue(self): return self.venue

class Citation(IdentifiableEntity):
    def __init__(self, id, creation, timespan, citing_entity, cited_entity):
        self.creation = creation
        self.timespan = timespan
        self.citing_entity = citing_entity 
        self.cited_entity = cited_entity    
        super().__init__(id)
    def getCreation(self): return self.creation
    def getTimespan(self): return self.timespan
    def getCitingEntity(self): return self.citing_entity
    def getCitedEntity(self): return self.cited_entity

class AuthorSelfCitation(Citation):
    pass     

class JournalSelfCitation(Citation):
    pass


class Handler:
    def __init__(self):
        self.dbPathOrUrl = ""          
    def getDbPathOrUrl(self):
        return self.dbPathOrUrl
    def setDbPathOrUrl(self, pathOrUrl):
        if isinstance(pathOrUrl, str) and pathOrUrl != "":
            self.dbPathOrUrl = pathOrUrl
            return True
        return False                 

class UploadHandler(Handler):
    def __init__(self):
        super().__init__()
    def pushDataToDb(self, path):
        pass                      

class QueryHandler(Handler):
    def __init__(self):
        super().__init__()
    def getById(self, id):
        pass                          


class BibliographicEntityUploadHandler(UploadHandler):
    def pushDataToDb(self, path):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)        # list of dicts
        entities, ids, authors = [], [], []

        offset = 0
        with connect(self.getDbPathOrUrl()) as con:
            try:
                offset = read_sql("SELECT COUNT(*) AS n FROM BibEntity", con)["n"][0]
            except Exception:
                offset = 0     

        for i, rec in enumerate(data):

            internal_id = "be-" + str(offset + i)

            entities.append({
                "internalId": internal_id,
                "title": rec.get("title", ""),
                "publication_date": rec.get("pub_date") or None,
                "venue": rec.get("venue") or ""    
            })

            for single_id in rec.get("id", []):
                ids.append({"internalId": internal_id, "id": single_id})

            for author in rec.get("author", []):
                authors.append({"internalId": internal_id, "author": author})

        entities_df = DataFrame(entities)
        ids_df      = DataFrame(ids)
        authors_df  = DataFrame(authors)

        with connect(self.getDbPathOrUrl()) as con:

            entities_df.to_sql("BibEntity", con, if_exists="append", index=False)
            ids_df.to_sql("Identifier", con, if_exists="append", index=False)
            authors_df.to_sql("Author", con, if_exists="append", index=False)
        return True
    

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
    

class CitationUploadHandler(UploadHandler):

    def pushDataToDb(self, path):
        df = read_csv(path, keep_default_na=False, dtype=str)

        g = Graph()
        for _, row in df.iterrows():
            subject = MY["citation/" + row["oci"]]      
            g.add((subject, RDF.type, MY["Citation"]))

            if row["author_sc"] == "yes":
                g.add((subject, RDF.type, MY["AuthorSelfCitation"]))
            if row["journal_sc"] == "yes":
                g.add((subject, RDF.type, MY["JournalSelfCitation"]))

           
            g.add((subject, MY["oci"],             Literal(row["oci"])))
            g.add((subject, MY["hasCitingEntity"], Literal(row["citing"])))
            g.add((subject, MY["hasCitedEntity"],  Literal(row["cited"])))
            g.add((subject, MY["creation"],        Literal(row["creation"])))
            g.add((subject, MY["timespan"],        Literal(row["timespan"])))

        store = SPARQLWrapper(self.getDbPathOrUrl())
        store.setMethod(POST)
        nt = g.serialize(format="nt")                
        lines = [ln for ln in nt.split("\n") if ln.strip()]
        batch = 500
        for start in range(0, len(lines), batch):
            chunk = "\n".join(lines[start:start + batch])
            store.setQuery("INSERT DATA { " + chunk + " }")
            store.query()

        return True

class CitationQueryHandler(QueryHandler):
    _PREFIX = "PREFIX my: <https://github.com/yourname/project/>"

    def getAllCitations(self):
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
        conditions = []
        if start_date:
            conditions.append('?creation >= "%s"' % start_date)
        if end_date:
            conditions.append('?creation <= "%s"' % end_date)
        filter_clause = ""
        if conditions:
            conditions.append('?creation != ""')
            filter_clause = "FILTER(" + " && ".join(conditions) + ")"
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


class BasicQueryEngine:
    def __init__(self):
        self.citationQuery = []             
        self.bibliographicEntityQuery = []  

    def cleanCitationHandlers(self):
        self.citationQuery = []
        return True

    def cleanBibliographicEntityHandlers(self):
        self.bibliographicEntityQuery = []
        return True

    def addCitationHandler(self, handler):
        self.citationQuery.append(handler)
        return True

    def addBibliographicEntityHandler(self, handler):
        self.bibliographicEntityQuery.append(handler)
        return True
    
    def _split(self, value):
        if value is None or isinstance(value, float) or value == "":
            return []
        return value.split("; ")
    
    def _rowToBibEntity(self, row):
        return BibliographicEntity(
            id=self._split(row["ids"]),
            title=row["title"],
            authors=self._split(row["authors"]),
            publication_date=row["publication_date"] if isinstance(row["publication_date"], str) else "",
            venue=row["venue"])
    
    def _findBibEntityById(self, id):
        for handler in self.bibliographicEntityQuery:
            df = handler.getById(id)
            if df is not None and len(df) > 0:
                return self._rowToBibEntity(df.iloc[0])
        return None

    def _rowToCitation(self, row, cls=Citation, resolve=False):
        citing = self._findBibEntityById(row["citing"]) if resolve else None
        cited  = self._findBibEntityById(row["cited"])  if resolve else None
        if citing is None:
            citing = BibliographicEntity([row["citing"]], "", [], "", "")
        if cited is None:
            cited = BibliographicEntity([row["cited"]], "", [], "", "")

        creation = row["creation"] if isinstance(row["creation"], str) else ""
        timespan = row["timespan"] if isinstance(row["timespan"], str) else ""
        return cls(
            id=[row["oci"]],
            creation=creation,
            timespan=timespan,
            citing_entity=citing,
            cited_entity=cited)

    # bibliographic-entity queries (relational data) 
    def getAllBibliographicEntities(self):
        result = []
        for handler in self.bibliographicEntityQuery:
            df = handler.getAllBibliographicEntities()
            for _, row in df.iterrows():
                result.append(self._rowToBibEntity(row))
        return result
    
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

    def getBibliographicEntitiesWithinPublicationDate(self, start_date, end_date):
        result = []
        for handler in self.bibliographicEntityQuery:
            df = handler.getBibliographicEntitiesWithinPublicationDate(start_date, end_date)
            for _, row in df.iterrows():
                result.append(self._rowToBibEntity(row))
        return result
    
    def getBibliographicEntitiesWithinDate(self, start_date, end_date):
        return self.getBibliographicEntitiesWithinPublicationDate(start_date, end_date)
    
    def getBibliographicEntitiesWithVenue(self, venue):
        result = []
        for handler in self.bibliographicEntityQuery:
            df = handler.getBibliographicEntitiesWithVenue(venue)
            for _, row in df.iterrows():
                result.append(self._rowToBibEntity(row))
        return result
    
    # Citation-entity queries (relational data) 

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

    # lookup by id 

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
        return None   
    
class FullQueryEngine(BasicQueryEngine):
 
    def _idsOfBibEntities(self, df_rows):
        ids = set()
        for _, row in df_rows.iterrows():
            ids.update(self._split(row["ids"]))
        return ids
 
    def _idsWithAuthor(self, author_name):
        ids = set()
        for handler in self.bibliographicEntityQuery:
            ids |= self._idsOfBibEntities(handler.getBibliographicEntitiesWithAuthor(author_name))
        return ids
 
    def _idsWithVenue(self, venue_name):
        ids = set()
        for handler in self.bibliographicEntityQuery:
            ids |= self._idsOfBibEntities(handler.getBibliographicEntitiesWithVenue(venue_name))
        return ids
 
    def _idsWithTitle(self, title, start_date=None, end_date=None):
        ids = set()
        for handler in self.bibliographicEntityQuery:
            df = handler.getBibliographicEntitiesWithTitle(title)
            for _, row in df.iterrows():
                pub = row["publication_date"]
                if start_date or end_date:
                    if not isinstance(pub, str) or pub == "":
                        continue      
                    if start_date and pub < start_date:
                        continue
                    if end_date and pub > end_date:
                        continue
                ids.update(self._split(row["ids"]))
        return ids
 
    def getAuthorSelfCitationsByName(self, author_name):
        result = []
        name = (author_name or "").lower()
        candidate_ids = self._idsWithAuthor(author_name)  
        for handler in self.citationQuery:
            df = handler.getAllAuthorSelfCitations()
            for _, row in df.iterrows():
                if row["citing"] not in candidate_ids or row["cited"] not in candidate_ids:
                    continue
                citing = self._findBibEntityById(row["citing"])
                cited = self._findBibEntityById(row["cited"])
                if citing is None or cited is None:
                    continue
                citing_match = {a for a in citing.getAuthors() if name in a.lower()}
                cited_match = {a for a in cited.getAuthors() if name in a.lower()}
                if citing_match & cited_match:
                    creation = row["creation"] if isinstance(row["creation"], str) else ""
                    timespan = row["timespan"] if isinstance(row["timespan"], str) else ""
                    result.append(AuthorSelfCitation(
                        id=[row["oci"]],
                        creation=creation,
                        timespan=timespan,
                        citing_entity=citing,
                        cited_entity=cited))
        return result
 
    def getJournalSelfCitationsByName(self, journal_name):
        result = []
        name = (journal_name or "").lower()
        candidate_ids = self._idsWithVenue(journal_name)   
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
                    creation = row["creation"] if isinstance(row["creation"], str) else ""
                    timespan = row["timespan"] if isinstance(row["timespan"], str) else ""
                    result.append(JournalSelfCitation(
                        id=[row["oci"]],
                        creation=creation,
                        timespan=timespan,
                        citing_entity=citing,
                        cited_entity=cited))
        return result
 
    def getCitationsOfBibEntityByTitleWithinDate(self, bib_entity_title, min_date, max_date):
        ids = self._idsWithTitle(bib_entity_title, min_date, max_date)
        result = []
        for handler in self.citationQuery:
            df = handler.getAllCitations()
            for _, row in df.iterrows():
                if row["cited"] in ids:
                    result.append(self._rowToCitation(row, Citation, resolve=False))
        return result
 
    def getReferencesOfBibEntityByTitleWithinTimespan(self, bib_entity_title, min_timespan, max_timespan):
        ids = self._idsWithTitle(bib_entity_title)
        result = []
        for handler in self.citationQuery:
            df = handler.getCitationsWithinTimespan(min_timespan, max_timespan)
            for _, row in df.iterrows():
                if row["citing"] in ids:
                    result.append(self._rowToCitation(row, Citation, resolve=False))
        return result

    


        



    