"""Curated schema contract exposed to UI and future NL2SQL planners."""

SCHEMA_CATALOG = {
    "version": "V1.0",
    "tables": [
        {"name": "Customer", "source": "Chinook", "domain": "customer", "meaning": "客户", "description": "数字音乐商店的注册客户、消费者、购买者或听众，可连接订单分析购买行为", "aliases": ["客户", "用户", "消费者", "购买者", "听众"], "columns": [
            {"name": "CustomerId", "type": "INTEGER", "role": "primary_key"},
            {"name": "FirstName", "type": "NVARCHAR", "meaning": "名"},
            {"name": "LastName", "type": "NVARCHAR", "meaning": "姓"},
            {"name": "Country", "type": "NVARCHAR", "meaning": "客户所在国家", "aliases": ["客户国家", "所属国家", "听众所在国家"], "sample_values": ["Canada", "USA", "Brazil", "France", "Germany", "United Kingdom"], "value_aliases": {"加拿大": "Canada", "美国": "USA", "巴西": "Brazil", "法国": "France", "德国": "Germany", "英国": "United Kingdom"}},
        ]},
        {"name": "Invoice", "source": "Chinook", "domain": "order", "meaning": "订单", "description": "客户购买形成的发票头，一张发票一行", "aliases": ["订单", "发票", "交易", "购买"], "columns": [
            {"name": "InvoiceId", "type": "INTEGER", "role": "primary_key"},
            {"name": "CustomerId", "type": "INTEGER", "role": "foreign_key"},
            {"name": "InvoiceDate", "type": "DATETIME", "meaning": "订单日期"},
            {"name": "Total", "type": "NUMERIC", "meaning": "订单总额"},
        ]},
        {"name": "InvoiceLine", "source": "Chinook", "domain": "order", "meaning": "订单明细", "description": "购买曲目的明细事实表，一条购买明细一行", "aliases": ["订单明细", "购买明细", "销量"], "columns": [
            {"name": "InvoiceLineId", "type": "INTEGER", "role": "primary_key"},
            {"name": "InvoiceId", "type": "INTEGER", "role": "foreign_key"},
            {"name": "TrackId", "type": "INTEGER", "role": "foreign_key"},
            {"name": "UnitPrice", "type": "NUMERIC", "meaning": "单价"},
            {"name": "Quantity", "type": "INTEGER", "meaning": "购买数量"},
        ]},
        {"name": "Track", "source": "Chinook", "domain": "music", "meaning": "曲目", "description": "可购买的歌曲或音乐曲目", "aliases": ["曲目", "歌曲", "音乐"], "columns": [
            {"name": "TrackId", "type": "INTEGER", "role": "primary_key"},
            {"name": "Name", "type": "NVARCHAR", "meaning": "曲目名称"},
            {"name": "AlbumId", "type": "INTEGER", "role": "foreign_key"},
            {"name": "GenreId", "type": "INTEGER", "role": "foreign_key"},
        ]},
        {"name": "Genre", "source": "Chinook", "domain": "music", "meaning": "音乐类型", "description": "曲目所属的音乐流派、风格或类别", "aliases": ["音乐类型", "流派", "曲风", "风格"], "columns": [
            {"name": "GenreId", "type": "INTEGER", "role": "primary_key"},
            {"name": "Name", "type": "NVARCHAR", "meaning": "类型名称"},
        ]},
        {"name": "Album", "source": "Chinook", "domain": "music", "meaning": "专辑", "aliases": ["专辑", "唱片"], "columns": [
            {"name": "AlbumId", "type": "INTEGER", "role": "primary_key"},
            {"name": "Title", "type": "NVARCHAR", "meaning": "专辑标题"},
            {"name": "ArtistId", "type": "INTEGER", "role": "foreign_key"},
        ]},
        {"name": "Artist", "source": "Chinook", "domain": "music", "meaning": "艺术家", "aliases": ["艺术家", "歌手", "乐队"], "columns": [
            {"name": "ArtistId", "type": "INTEGER", "role": "primary_key"},
            {"name": "Name", "type": "NVARCHAR", "meaning": "艺术家名称"},
        ]},
        {"name": "sales_records", "source": "local_demo", "domain": "operations", "meaning": "经营销售样例", "description": "2024年华东、华南、华北经营订单和已确认退款的演示数据", "aliases": ["经营", "区域销售", "净销售额", "退款"], "columns": [
            {"name": "id", "type": "INTEGER", "role": "primary_key"},
            {"name": "region", "type": "VARCHAR", "meaning": "服务区域"},
            {"name": "order_date", "type": "DATE", "meaning": "订单确认日期"},
            {"name": "amount", "type": "NUMERIC", "meaning": "订单金额"},
            {"name": "refunded", "type": "NUMERIC", "meaning": "已确认退款"},
        ]},
    ],
    "relationships": [
        {"from": "Invoice.CustomerId", "to": "Customer.CustomerId", "cardinality": "N:1"},
        {"from": "InvoiceLine.InvoiceId", "to": "Invoice.InvoiceId", "cardinality": "N:1"},
        {"from": "InvoiceLine.TrackId", "to": "Track.TrackId", "cardinality": "N:1"},
        {"from": "Track.GenreId", "to": "Genre.GenreId", "cardinality": "N:1"},
        {"from": "Track.AlbumId", "to": "Album.AlbumId", "cardinality": "N:1"},
        {"from": "Album.ArtistId", "to": "Artist.ArtistId", "cardinality": "N:1"},
    ],
    "metrics": [
        {"name":"line_sales_revenue","business_name":"曲目维度销售收入","aliases":["销售额","销售收入","收入"],"expression":"SUM(InvoiceLine.UnitPrice * InvoiceLine.Quantity)","grain":"invoice_line","source":"Chinook","required_tables":["InvoiceLine"],"dimension_hints":["曲目","歌曲","音乐类型","流派","专辑","艺术家","歌手","乐队"]},
        {"name": "sales_revenue", "business_name": "销售收入", "aliases": ["销售额", "销售收入", "消费金额"], "expression": "SUM(Invoice.Total)", "grain": "invoice", "source": "Chinook"},
        {"name": "net_sales", "business_name": "净销售额", "aliases": ["净销售额", "净销额"], "expression": "SUM(amount - refunded)", "grain": "sales_record", "source": "local_demo"},
        {"name": "sales_volume", "business_name": "购买数量", "aliases": ["销量", "购买量", "购买数量"], "expression": "SUM(InvoiceLine.Quantity)", "grain": "invoice_line", "source": "Chinook", "required_tables": ["InvoiceLine"]},
    ],
}

# Full upstream field coverage. Chinese descriptions are team annotations;
# physical table/column identities come from Chinook's bundled official DDL.
_EXTRA_COLUMNS = {
    'Customer': [('Company','所属公司'),('Address','地址'),('City','城市'),('State','州或省'),('PostalCode','邮编'),('Phone','电话'),('Fax','传真'),('Email','电子邮箱'),('SupportRepId','客服员工编号')],
    'Invoice': [('BillingAddress','账单地址'),('BillingCity','账单城市'),('BillingState','账单州或省'),('BillingCountry','账单国家'),('BillingPostalCode','账单邮编')],
    'Track': [('MediaTypeId','媒体格式编号'),('Composer','作曲者'),('Milliseconds','曲目时长，单位毫秒'),('Bytes','文件大小，单位字节'),('UnitPrice','曲目目录单价，区别于成交明细单价')],
}
_INTEGER_COLUMNS = {'SupportRepId','MediaTypeId','Milliseconds','Bytes','EmployeeId','ReportsTo','PlaylistId','TrackId'}
for _table in SCHEMA_CATALOG['tables']:
    for _name, _meaning in _EXTRA_COLUMNS.get(_table['name'], []):
        _table['columns'].append({'name':_name, 'type':'INTEGER' if _name in _INTEGER_COLUMNS else 'NUMERIC' if _name == 'UnitPrice' else 'NVARCHAR', 'meaning':_meaning})

SCHEMA_CATALOG['tables'].extend([
    {'name':'Employee','source':'Chinook','domain':'staff','meaning':'员工','description':'客服、销售支持及员工主管关系','aliases':['员工','客服','销售代表','主管'],
     'columns':[{'name':name,'type':'INTEGER' if name in _INTEGER_COLUMNS else 'DATETIME' if name in {'BirthDate','HireDate'} else 'NVARCHAR','meaning':meaning}
                for name,meaning in [('EmployeeId','员工编号'),('LastName','姓'),('FirstName','名'),('Title','职位'),('ReportsTo','主管员工编号'),('BirthDate','出生日期'),('HireDate','入职日期'),('Address','地址'),('City','城市'),('State','州或省'),('Country','国家'),('PostalCode','邮编'),('Phone','电话'),('Fax','传真'),('Email','电子邮箱')]]},
    {'name':'MediaType','source':'Chinook','domain':'music','meaning':'媒体格式','aliases':['媒体格式','音频格式','文件类型'],
     'columns':[{'name':'MediaTypeId','type':'INTEGER','role':'primary_key'},{'name':'Name','type':'NVARCHAR','meaning':'格式名称'}]},
    {'name':'Playlist','source':'Chinook','domain':'playlist','meaning':'播放列表','aliases':['播放列表','歌单'],
     'columns':[{'name':'PlaylistId','type':'INTEGER','role':'primary_key'},{'name':'Name','type':'NVARCHAR','meaning':'播放列表名称'}]},
    {'name':'PlaylistTrack','source':'Chinook','domain':'playlist','meaning':'播放列表曲目关联','description':'一首曲目可进入多个歌单，不得把加入歌单次数等同于销量','aliases':['歌单曲目','播放列表明细'],
     'columns':[{'name':'PlaylistId','type':'INTEGER','role':'foreign_key'},{'name':'TrackId','type':'INTEGER','role':'foreign_key'}]},
])
SCHEMA_CATALOG['relationships'].extend([
    {'from':'Customer.SupportRepId','to':'Employee.EmployeeId','cardinality':'N:1'},
    {'from':'Employee.ReportsTo','to':'Employee.EmployeeId','cardinality':'N:1'},
    {'from':'Track.MediaTypeId','to':'MediaType.MediaTypeId','cardinality':'N:1'},
    {'from':'PlaylistTrack.PlaylistId','to':'Playlist.PlaylistId','cardinality':'N:1'},
    {'from':'PlaylistTrack.TrackId','to':'Track.TrackId','cardinality':'N:1'},
])
