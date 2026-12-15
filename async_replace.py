import re

path = r"C:\Users\himan\Downloads\CodeMend-main\codrabitt-clone\app\main.py"

with open(path, "r", encoding="utf-8") as f:
    content = f.read()

# Replace db.execute( with await db.execute( (but not already await)
content = re.sub(r'(?<![\w.])(await\s+)?db\.execute\(', r'await db.execute(', content)

# Replace db.commit() with await db.commit() (but not already await)
content = re.sub(r'(?<![\w.])(await\s+)?db\.commit\(\)', r'await db.commit()', content)

# Replace db.refresh( with await db.refresh( (but not already await)
content = re.sub(r'(?<![\w.])(await\s+)?db\.refresh\(', r'await db.refresh(', content)

# db.add() and db.delete() stay synchronous in SQLAlchemy 2.0 async - no await needed

# Replace with db.begin(): with async with db.begin():
content = re.sub(r'\bwith db\.begin\(\):', r'async with db.begin():', content)

with open(path, "w", encoding="utf-8") as f:
    f.write(content)

print("Done replacing db operations")
