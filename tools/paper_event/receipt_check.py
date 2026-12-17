"""Check pending, completed, expired and out-of-scope receipt lookups."""

from datetime import timedelta
import asyncio
from uuid import UUID, uuid4
from app.models.orm import PaperPacketModel, PaperFormModel, get_current_datetime
from app.helpers.human_surveys import paper
from venue import Room, session, select


async def main():
    async with Room("C", 2, 271) as r:
        await r.prepare()
        _, one = await r.phone(1, 1)
        _, two = await r.phone(2, 1)
        assert await r.read_receipt(one) == "continue"
        assert await r.read_receipt(two) == "continue"
        assert (await r.client.get(one.replace(r.fid, str(uuid4())))).status_code == 404
        await r.finish(1)
        async with session() as db:
            packet = await db.scalar(
                select(PaperPacketModel)
                .join(PaperFormModel)
                .where(PaperFormModel.uuid == UUID(r.fid), PaperPacketModel.number == 2)
            )
            packet.expires = get_current_datetime() - timedelta(minutes=1)
            await db.flush()
            await paper.recover_batches(db)
        assert await r.read_receipt(one) == "accepted"
        assert await r.read_receipt(two) == "unavailable"
        assert (await r.begin(2)).status_code == 410
        assert len(await r.results()) == 1
        print("Pending, completed, expired and wrong-form receipt checks passed.")


if __name__ == "__main__":
    asyncio.run(main())
