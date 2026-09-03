import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import dotenv_values

env = dotenv_values("/app/backend/.env")


async def main():
    cli = AsyncIOMotorClient(env["MONGO_URL"])
    db = cli[env["DB_NAME"]]
    q = {"name": {"$regex": "^TEST_UTM"}}
    docs = await db.leads.find(q, {"_id": 0, "id": 1, "name": 1}).to_list(100)
    print("purging:", docs)
    ids = [d["id"] for d in docs]
    if ids:
        print((await db.leads.delete_many({"id": {"$in": ids}})).deleted_count, "leads deleted")
        print((await db.messages.delete_many({"lead_id": {"$in": ids}})).deleted_count, "messages deleted")
    cli.close()

asyncio.run(main())
