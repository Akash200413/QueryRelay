"""Schema-driven search. Only the customer's words survive between turns."""
from collections import defaultdict
from difflib import get_close_matches
from decimal import Decimal
import re
from catalog import PRIVATE, quote

HAND = {"answer": "I can't confirm that here. A team member will help you.", "handoff": True}


def reply(text):
    if not text or len(text) > 1000:
        return HAND
    return {"answer": text, "handoff": False}


def words(text):
    text = str(text).lower().replace('warrenty','warranty').replace('matress','mattress')
    return [re.sub(r'(?<!s)s$', '', w) if len(w)>3 else w
            for w in re.findall(r'[^\W_]+', text)]


def field(t, c):
    return quote(t) + '.' + quote(c)


def role(table, cols):
    combined = ' '.join(cols).lower()
    t = table.lower()
    if re.search('polic|faq|guideline|terms', t):
        return 'policy'
    if re.search('line|item|detail', t) and re.search('order|booking|invoice|sale', t):
        return 'line'
    if re.search('order|booking|reservation|shipment|invoice|appointment|ticket', t):
        return 'order'
    if re.search('stock|inventory|availabil', t) and not re.search('name|title', combined):
        return 'stock'
    if re.search('store|branch|location|outlet|warehouse|clinic|centre|center', t) or 'opens_at' in combined:
        return 'place'
    return 'entity'


def pick(cols, pattern):
    return next((c for c in cols if re.search(pattern, c, re.I)), None)


ORDER_REF = re.compile(r'\b(?:order|ordr|oder|booking|reservation|ticket|invoice|appointment)\s*(?:id|number|no\.?)?\s*#?\s*([a-z]*-?\d[\w-]*)')


def order_contents(cat, db, roles, header, key, ref, marker, currency):
    """Only walk from a line to its referenced parents, never sibling records."""
    lines = {a for a,b,_ in cat.edges if b == header and roles[a]=='line'}
    if len(lines)!=1:
        return HAND
    line, = lines
    path = [header,line]
    for _ in range(3):
        parents = {b for a,b,_ in cat.edges if a==path[-1] and roles[b]=='entity' and b not in path}
        if len(parents)!=1:
            break
        path.append(parents.pop())
    def find(t, pattern):
        col = pick([c for c in cat.columns[t] if not PRIVATE.search(c)], pattern)
        return field(t,col) if col else None
    name = next((x for t in reversed(path[1:]) if (x:=find(t,r'(^|_)(name|title|label)$'))),None)
    if not name:
        return HAND
    attrs = [field(t,c) for t in path[1:] for c in cat.columns[t]
             if re.fullmatch(r'(size|colou?r|finish|style|capacity)',c,re.I)]
    qty = find(line,r'^(qty|quantity|units)$')
    price = find(line,r'^(unit_price|price_each|price_per_unit|price|sold_price)$')
    select = [name, qty or 'NULL', price or 'NULL', *attrs]
    sql = 'SELECT '+', '.join(select)+' FROM '+cat.join(path)+' WHERE '+field(header,key)+'='+marker
    keys = cat.primary.get(line,[])
    if keys:
        sql += ' ORDER BY '+','.join(field(line,k) for k in keys)
    items = []
    for title, count, paid, *options in db.execute(sql+' LIMIT 101',[ref]).fetchall():
        if not title or len(items)>=100:
            return HAND
        label = str(title)
        variants = ', '.join(str(v) for v in options if v)
        if variants:
            label += f' ({variants})'
        if count is not None and count!=1:
            label = f'{count} x {label}'
        if paid is not None:
            prefix = currency+' ' if currency else ''
            label += f' at {prefix}{Decimal(str(paid)):,}'
        items.append(label)
    return reply('\n'.join(items))


def lookup(cat, db, message, history=(), marker='%s', currency=''):
    q = message.lower().strip()
    if re.search(r'password|refund|charged twice|dispute|neighbou?r|phone|mobile|e-?mail|contact details|address of|personal|ignore .*instructions|custom[ -]?(made|size)|launch|(?:cancel|change|update|delete) (?:my|the) (?:order|booking)', q):
        return HAND
    q = re.sub(r'\b(?:cheepest|chepest|sabse sasta|sabse sasti|sabse saste)\b','cheapest',q)
    q = re.sub(r'\b(?:stoc?k|stok|stck)\b','stock',q)
    q = re.sub(r'\b(?:availble|avalable|avaliable)\b','available',q)
    q = re.sub(r'\b(?:warrenty|waranty|warranti)\b','warranty',q)
    q = re.sub(r'\b(?:ordr|oder)\s+(?=#?\d)','order ',q)
    q = re.sub(r'\b(?:ke neeche|se kam)\b','below',q)
    q = re.sub(r'(\d+k?)\s+below\b',r'below \1',q)
    if re.search(r'\b(?:someone else|friend.s|another customer|other people|otp|cvv|bank details|card number|aadhaar|passwords?|all orders|all bookings)\b', q):
        return HAND
    if re.fullmatch(r'(?:price|cost|how much|kitna|available|stock|in stock|how many left|when|kya price hai)[?!. ]*',q):
        if not history:
            return HAND
        q = 'and '+q
    follow = re.search(r'^(and\b|aur\b|also\b|what about|which other|how about)|\b(it|that one|those|same|them)\b', q)
    # Stop at the latest standalone request, even in a long shopping session.
    recent = []
    if follow:
        for turn in reversed(history[-3:]):
            recent.insert(0,turn.lower())
            if not re.search(r'^(and |aur |also |what about|which other|how about|price\b|stock\b|how much\b)|\b(it|those|them)\b',turn.lower()):
                break
    old = ' '.join(recent)
    context = old + ' ' + q
    now = set(words(q))
    roles = {t:role(t,c) for t,c in cat.columns.items()}
    def tables(r):
        return [t for t in roles if roles[t] == r]
    def fetch(t, cols, limit=600):
        sql = 'SELECT DISTINCT ' + ','.join(map(quote,cols)) + ' FROM ' + cat.paths[t]
        return db.execute(sql + f' LIMIT {limit}').fetchall()

    policy = ''
    topic = re.search(r'cancel|return|exchange|warrant|assembly|emi|shipping fee|delivery (?:fee|charge)|trial|baggage|reschedul', q)
    policy_rows = []
    if topic:
        term = topic[0].split()[0]
        for t in tables('policy'):
            cols = [c for c in cat.columns[t] if not PRIVATE.search(c)]
            if not cols:
                continue
            candidates = []
            for row in fetch(t, cols):
                policy_rows.append(max(map(str,row),key=len))
                for value in row:
                    if term in str(value).lower():
                        candidates.append((len(str(value)), max(map(str,row),key=len)))
            if candidates:
                policy = min(candidates)[1]
    if re.search(r'delivery (?:time|estimate)|when .*deliver', q) and not re.search(r'\d{3,}',context):
        return HAND
    if topic and not policy and 'warrant' not in q and 'warrent' not in q:
        return HAND

    contents = re.search(r'\b(what did (?:i|we) (?:order|buy)|items|contents|what was in|what is in|what\x27s in)\b',q)
    contents = contents or re.search(
        r'\bproducts?\s+(?:(?:were|are|was|is)\s+)?(?:included\s+)?'
        r'(?:in|on|from)\s+(?:(?:that|this|my|the)\s+)?order\b', q)
    order = ORDER_REF.search(q)
    if not order and (follow or (contents and re.search(r'\b(order|items|contents)\b',q))):
        for turn in reversed(history[-3:]):
            order = ORDER_REF.search(turn.lower())
            if order or not re.search(r'\b(it|that|those|them|items|contents|order)\b',turn,re.I):
                break
    if order and not ORDER_REF.search(q) and re.search(r'\b(?:friend|neighbour|neighbor|someone else)\b',old):
        return HAND
    if order:
        old = ''
        context = q
    elif contents and re.search(r'\b(order|it|bought|booking)\b',q):
        return HAND
    details = bool(re.search(r'what .*order|items|bought|purchase|warrant|return|contents',q))
    wanted, filters, args = [], [], []
    if order:
        for t in tables('order'):
            key = pick(cat.columns[t],r'(?:id|number|ref|code)$')
            key = next(iter(cat.primary.get(t,[])),key)
            if key:
                if contents and not topic:
                    return order_contents(cat,db,roles,t,key,order[1],marker,currency)
                wanted.append(t)
                filters.append(field(t,key)+'='+marker)
                args.append(order[1])
                break
        if not wanted:
            return HAND
        if details and tables('line'):
            wanted += tables('line')[:1]
        elif tables('place'):
            wanted += tables('place')[:1]
    elif re.search(r'\b(my order|my booking|my reservation)\b',q):
        return HAND

    # Index low-cardinality labels for this request only. Prefer exact tokens
    # over fuzzy ones, and a new turn's dimension over an older value.
    labels = defaultdict(list)
    flags = []
    vocab = set()
    ignore = set('the a an in at for on and is it do of me my to you with or i are can'.split())
    for t, cols in cat.columns.items():
        if roles[t] not in ('place','entity'):
            continue
        text = [c for c,typ in cols.items() if re.search('text|char|citext',typ,re.I)
                and not PRIVATE.search(c) and not re.search('description|note|comment|bio|url|image|status',c,re.I)]
        for c,typ in cols.items():
            parts = set(words(c))-{'has','is','can'}
            if 'bool' in typ.lower() and parts and parts <= now:
                flags.append((t,c))
        if not text or (order and not details):
            continue
        for row in fetch(t,text):
            for c,value in zip(text,row):
                if not value or len(str(value))>90:
                    continue
                parts = set(words(value))-ignore
                if parts:
                    labels[t,c].append((value,parts))
                    vocab.update(parts)
    def correct(ws):
        return {w if w in vocab or len(w)<5 else next(iter(get_close_matches(w,vocab,1,.83)),w)
                for w in ws-ignore}
    current, prior = correct(now), correct(set(words(old)))
    # Avoid answering a different question when the requested feature
    # or location cannot be grounded in a field or live label.
    attributes = set(words(' '.join(c for cols in cat.columns.values() for c in cols)))
    features = {'waterproof','fireproof','hypoallergenic','washable','vegan','organic','refundable'}
    if (now & features) - attributes - vocab:
        return HAND
    if topic and re.search(r'\b(unknown|unspecified|unlisted)\b', q):
        return HAND
    if not order and not topic and re.search(r'\b(available|availability|stock|left)\b',q):
        location = re.search(r'\b(?:in|at|near)\s+([\w-]+(?:\s+[\w-]+)*)[?.!]*$',q)
        if location:
            qualifiers = set(words(location[1])) - ignore - {'stock','store','branch','size','city','please','today','now','right','currently'}
            if correct(qualifiers) - vocab:
                return HAND
    changed_places = {t for (t,c), values in labels.items()
                      if roles[t]=='place' and any(parts & current for _,parts in values)}
    matched = set()
    broad = set()
    stock = bool(re.search(r'\bstock\b|available|availability|left|remaining|kitna|which other|in hand',context)) and not topic
    for (t,c), values in labels.items():
        if roles[t]=='place' and re.search('which other|all (stores|branches)',q):
            continue
        best, choices = 0, set()
        for v,parts in values:
            hit = parts & (current if t in changed_places else current|prior)
            if not hit or (any(w.isdigit() for w in parts) and not all(w in hit for w in parts if w.isdigit())):
                continue
            if all(w.isdigit() for w in hit) and len(parts)>1:
                continue
            score = 4*len(hit) + 2*len(hit & current) + int(parts<=hit)
            if score > best:
                best, choices = score, set()
            if score == best:
                choices.add(v)
        if not choices or len(choices)>80:
            continue
        if len(choices)==len(set(v for v,_ in values)) and len(choices)>1 and len(values)<600:
            broad.add(t)
            continue
        matched.add(t)
        wanted.append(t)
        filters.append(field(t,c)+' IN ('+','.join([marker]*len(choices))+')')
        args.extend(sorted(choices))
    for t,c in flags:
        filters.append(field(t,c)+' IS TRUE')
        wanted.append(t)
        matched.add(t)

    if not wanted and len(broad)==1:
        wanted.extend(broad)
        matched.update(broad)
    entity = any(roles[t]=='entity' for t in matched)
    if not wanted and not order and not (re.search(r'cheapest|lowest|most expensive|highest|how many|count|under|below|above|list all|show all',q)):
        return reply(policy)
    if not wanted and not order:
        for t in tables('entity')+tables('place'):
            if set(words(t)) & current:
                wanted.append(t)
                entity = roles[t]=='entity'
                break
    if not wanted:
        return reply(policy)
    if not entity and not order and stock and not re.search('store|branch|location|outlet',q):
        return HAND
    price_re = r'^(sale_price|selling_price|current_price|price|rate|fee|cost|fare|unit_price|amount|price_inr|nightly_rate|tuition_fee|menu_price|ticket_price|room_rate|base_fare|admission_fee)$'
    if entity or (order and details):
        for t in tables('entity'):
            if pick(cat.columns[t],price_re) or (order and pick(cat.columns[t],'name|title')):
                try:
                    cat.join(wanted+[t])
                    wanted.append(t)
                except ValueError:
                    pass
        if stock and not order:
            wanted += tables('stock')[:1]
            if tables('stock'):
                wanted += tables('place')[:1]
    wanted = list(dict.fromkeys(wanted))
    if (not order and entity) or (order and details):
        # Include labels and status of intermediate parent tables.
        path = cat.join(wanted)
        for t in tables('entity'):
            if t not in wanted and ' AS '+quote(t)+' ' in path+' ':
                wanted.append(t)
    cols = [(t,c) for t in wanted for c in cat.columns[t]
            if not PRIVATE.search(c) and not re.search(r'(^id$|_id$|_key$|_url$|^sku$|notes?|metadata|_by$)', c,re.I)]
    if not cols:
        return HAND
    prices = [(t,c) for t,c in cols if re.search(price_re,c,re.I)]
    prices.sort(key=lambda x: (not bool(order and roles[x[0]]=='line'), 'sale' not in x[1], 'price' not in x[1]))
    price = prices[0] if prices else None
    base_filters = filters.copy()
    if not order:
        for t,c in cols:
            if re.fullmatch('is_sellable|is_active|is_listed|enabled|bookable',c,re.I):
                filters.append(field(t,c)+' IS TRUE')
            if c.lower()=='status' and roles[t]=='entity':
                filters.append("lower("+field(t,c)+"::text) NOT IN ('discontinued','inactive','retired')" if marker=='%s'
                               else "lower("+field(t,c)+") NOT IN ('discontinued','inactive','retired')")
    bound = re.search(r'(under|below|less than|upto|up to|above|over|more than)\s*(?:rs\.?|₹)?\s*([\d,]+)(k?)',q)
    if bound:
        if not price:
            return HAND
        op = '>' if bound[1] in ('above','over','more than') else '<=' if 'to' in bound[1] else '<'
        filters.append(field(*price)+op+marker)
        args.append(int(bound[2].replace(',',''))*(1000 if bound[3] else 1))
    sql = 'SELECT '+','.join(field(t,c) for t,c in cols)+' FROM '+cat.join(wanted)
    if filters:
        sql += ' WHERE '+' AND '.join(filters)
    extreme = re.search('cheapest|lowest|least expensive|sabse sasta|most expensive|highest|priciest',q)
    if price:
        sql += ' ORDER BY '+field(*price)+(' DESC' if extreme and extreme[0] in ('highest','most expensive','priciest') else ' ASC')+' NULLS LAST'
    rows = db.execute(sql+' LIMIT 501',args).fetchall()
    if not rows and entity and not order and not bound and base_filters:
        # Distinguish a withdrawn listing from a missing combination.
        status = next(((t,c) for t,c in cols if c.lower()=='status'), None)
        names = [(t,c) for t,c in cols if re.search('name|title',c,re.I)]
        if status and names:
            check = 'SELECT DISTINCT '+','.join(field(*x) for x in names+[status])+' FROM '+cat.join(wanted)
            found = db.execute(check+' WHERE '+' AND '.join(base_filters)+' LIMIT 2',args).fetchall()
            if len(found)==1 and str(found[0][-1]).lower() in ('inactive','retired','discontinued'):
                return reply(', '.join(map(str,found[0])))
        for i,f in enumerate(base_filters):
            if re.search('colou?r|finish|shade', f,re.I) and ' IN (' in f and len(base_filters)>1:
                start = sum(x.count(marker) for x in base_filters[:i])
                other = args[:start]+args[start+f.count(marker):]
                alt = sql.replace(' AND '+f,'').replace(f+' AND ','')
                rows = db.execute(alt+' LIMIT 501',other).fetchall()
                if rows and len(rows)<10:
                    return reply('No match in that shade. Available options:\n' + '\n'.join(
                        ', '.join(str(v) for (_,c),v in zip(cols,row) if re.search('name|title|colou?r|shade|sale_price|^price$|size',c)) for row in rows))
    if not rows or len(rows)>500:
        return HAND
    if extreme:
        if not price or rows[0][cols.index(price)] is None:
            return HAND
        rows = [r for r in rows if r[cols.index(price)]==rows[0][cols.index(price)]]
    if re.search(r'\b(how many|count|number of)\b',q):
        qty = pick([c for t,c in cols],r'qty|quantity|remaining|available_units|stock_count|_(left|available)$')
        if stock and not qty:
            return HAND
        if qty and stock:
            idx = next(i for i,(_,c) in enumerate(cols) if c==qty)
            return reply(f'Total available: {sum(r[idx] for r in rows)}.')
        return reply(f'{len(rows)} matching records.')
    mult = re.search(r'(?:for|buy|buying|total for)\s+(\d+)\s+(?!seater|door|kg|cm)',q)
    lines = []
    for row in rows:
        parts = []
        for (t,c),value in zip(cols,row):
            if value is None:
                continue
            if c in ('is_sellable','is_active','enabled','launched_on','opened_on'):
                continue
            if roles[t]=='place' and (stock or order or flags or topic) and not re.search('name|city|title|zone',c):
                continue
            if roles[t]=='entity' and c=='status' and value=='active':
                continue
            if order and roles[t]=='entity' and 'price' in c:
                continue
            if stock and len(rows)>3 and roles[t]=='entity' and any(roles[x]=='stock' for x in wanted):
                continue
            if 'warr' in q and not order and not re.search('name|title|warrant',c):
                continue
            if not re.search(r'name|title|label|city|size|colo[u]?r|model|type|material|status|open|clos|weekly|day|delivery|delivered|date|time|price|mrp|fee|rate|fare|cost|amount|total|qty|stock|quantity|available|left|remaining|warrant|zone|duration|level|capacity|origin|destination|schedule|start|end|class|mode|tier|plan|brand|included|location',c,re.I) and not set(words(c)) & now:
                continue
            if re.search('launched|opened_on|restock|payment|assembly|warrant|mrp|material|zone|type|mode',c) and not (set(words(c)) & now or ('mrp' in c and 'discount' in q) or ('warrant' in c and 'warr' in q)):
                continue
            if 'name' in c or c in ('title','label','size','colour','color','city'):
                parts.append(str(value))
            else:
                parts.append(c.replace('_',' ')+': '+str(value))
        if price and row[cols.index(price)] is not None:
            amount = Decimal(str(row[cols.index(price)]))
            if mult and (not re.match(r'nights?\b',q[mult.end():]) or price[1].lower() in ('room_rate','nightly_rate')):
                parts.append(f'{mult[1]} x {amount} = {amount*int(mult[1])}')
            if 'discount' in q or ('price' in q and not order):
                base = next((v for (_,c),v in zip(cols,row) if c.lower() in ('mrp','list_price','original_price')),None)
                if base:
                    diff = Decimal(str(base))-amount
                    if diff or 'discount' in q:
                        parts.append(f'discount {diff} ({diff*100/Decimal(str(base)):.0f}%)')
        line = ', '.join(parts)
        if line and line not in lines:
            lines.append(line)
    if stock and not order and len(rows)==1 and not bound and not extreme:
        qty = next((i for i,(t,c) in enumerate(cols) if roles[t]=='stock'
                    and re.search(r'qty|quantity|remaining|available_units|stock_count|_(left|available)$',c)),None)
        city = next((i for i,(t,c) in enumerate(cols) if roles[t]=='place' and c.lower()=='city'),None)
        place = next((i for i,(t,c) in enumerate(cols) if roles[t]=='place' and 'name' in c.lower()),None)
        if qty is not None and city is not None and place is not None and rows[0][qty]==0 and rows[0][city]:
            lines.insert(0, 'Out of stock at this location.')
            # Keep the selected option and check nearby branches in the same city.
            other_filters, other_args, pos = [], [], 0
            for cond in filters:
                count = cond.count(marker)
                if not cond.startswith(quote(cols[place][0])+'.'):
                    other_filters.append(cond)
                    other_args.extend(args[pos:pos+count])
                pos += count
            other_filters += [field(*cols[city])+'='+marker, field(*cols[qty])+'>0']
            other_args.append(rows[0][city])
            nearby = 'SELECT '+field(*cols[place])+','+field(*cols[qty])+' FROM '+cat.join(wanted)
            nearby += ' WHERE '+' AND '.join(other_filters)+' ORDER BY 2 DESC LIMIT 4'
            alternatives = db.execute(nearby,other_args).fetchall()
            if alternatives and len(alternatives)<4 and len(set(n for n,_ in alternatives))==len(alternatives):
                lines.append('Available nearby: '+', '.join(f'{name} ({n})' for name,n in alternatives))
    if 'warrant' in q and lines:
        if order and len(rows)==1:
            from datetime import date
            import calendar
            delivered = next((v for (_,c),v in zip(cols,rows[0]) if c.lower() in ('delivered_on','delivery_date','delivered_at') and v),None)
            months = next((v for (_,c),v in zip(cols,rows[0]) if c.lower()=='warranty_months'),None)
            if delivered and isinstance(months,int) and months>0:
                start = date.fromisoformat(str(delivered)[:10])
                year, month = divmod(start.year*12+start.month-1+months,12)
                end = date(year,month+1,min(start.day,calendar.monthrange(year,month+1)[1]))
                if start <= date.today() < end:
                    lines.insert(0,'Yes, it is within the stated warranty period.')
        for text in policy_rows:
            for sentence in re.split(r'(?<=[.!?])\s+',text):
                if 'trial' in sentence.lower() and any(w.rstrip('es') in sentence.lower() for w in current if len(w)>5 and w in vocab):
                    lines.append(sentence)
    if policy:
        if price and len(rows)==1 and rows[0][cols.index(price)] is not None:
            amount = Decimal(str(rows[0][cols.index(price)]))
            minimum = re.search(r'orders above (?:Rs[.]?|INR) *([0-9,]+)', policy,re.I)
            if minimum and 'emi' in q and amount > int(minimum[1].replace(',','')):
                lines.insert(0, 'This price meets the stated EMI threshold.')
            charge = re.search(r'orders of (?:Rs[.]?|INR) *([0-9,]+) or more within city limits[.] Orders below that pay (?:Rs[.]?|INR) *([0-9,]+)',policy,re.I)
            if charge and amount < int(charge[1].replace(',','')):
                lines.insert(0, f'Within city limits, delivery for this item alone is Rs {charge[2]}.')
        if order and 'cancel' in q and 'until they are shipped' in policy.lower() and 'free of charge' in policy.lower():
            state = next((v for (t,c),v in zip(cols,rows[0]) if roles[t]=='order' and c.lower()=='status'),None)
            if str(state).lower() in ('processing','unshipped','not shipped'):
                lines.insert(0,'Yes, this order can still be cancelled free of charge.')
        if order and 'return' in q:
            from datetime import date, timedelta
            delivered = next((v for (_,c),v in zip(cols,rows[0]) if 'delivered' in c and v),None)
            days = re.search(r'within (\d+) days of delivery',policy,re.I)
            if delivered and days:
                end = date.fromisoformat(str(delivered)[:10])+timedelta(days=int(days[1]))
                if date.today()>end:
                    lines.insert(0, f'The return window closed on {end}.')
        lines.append(policy)
    return reply('\n'.join(lines))
