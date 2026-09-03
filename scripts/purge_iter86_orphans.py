import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import dotenv_values

env = dotenv_values("/app/backend/.env")
IDS = [500240, 500244, 500245, 500246, 500247, 500248, 500249, 500250, 500251, 500252, 500253, 500254, 500255, 500256]


async def main():
    cli = AsyncIOMotorClient(env["MONGO_URL"])
    db = cli[env["DB_NAME"]]
    left = await db.leads.count_documents({"id": {"$in": IDS}})
    print("leads still present:", left)
    print("orphan messages deleted:", (await db.messages.delete_many({"lead_id": {"$in": IDS}})).deleted_count)
    print("remaining TEST_UTM leads:", await db.leads.count_documents({"name": {"$regex": "^TEST_UTM"}}))
    cli.close()

asyncio.run(main())
