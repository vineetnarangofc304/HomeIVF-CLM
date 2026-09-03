import asyncio, os
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import dotenv_values

env = dotenv_values("/app/backend/.env")
cli = AsyncIOMotorClient(env["MONGO_URL"])
db = cli[env["DB_NAME"]]

async def main():
    for lid in (133226, 133225, 133224, 133223):
        l = await db.leads.find_one({"id": lid}, {"_id": 0, "id": 1, "webhook_id": 1, "_utm_v": 1,
            "utm_source": 1, "utm_medium": 1, "utm_campaign": 1, "campaign_name": 1,
            "ads_platform": 1, "source_lead": 1, "custom": 1, "create_date": 1})
        print(l)
    print("--- counts ---")
    print("webhook leads:", await db.leads.count_documents({"webhook_id": {"$exists": True}}))
    print("webhook leads _utm_v!=2:", await db.leads.count_documents({"webhook_id": {"$exists": True}, "_utm_v": {"$ne": 2}}))
    print("campaign_name set & no utm_campaign (any):", await db.leads.count_documents({"campaign_name": {"$nin": [None, ""]}, "utm_campaign": {"$in": [None, ""]}}))
    print("campaign_name set & no utm_campaign & webhook_id:", await db.leads.count_documents({"campaign_name": {"$nin": [None, ""]}, "utm_campaign": {"$in": [None, ""]}, "webhook_id": {"$exists": True}}))
    print("campaign_name set & no utm_campaign & NO webhook_id:", await db.leads.count_documents({"campaign_name": {"$nin": [None, ""]}, "utm_campaign": {"$in": [None, ""]}, "webhook_id": {"$exists": False}}))
    print("source Website count:", await db.leads.count_documents({"source_lead": {"$regex": "^website$", "$options": "i"}}))

asyncio.run(main())
