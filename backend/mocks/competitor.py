from datetime import UTC, datetime, timedelta

from app.external.competitor import CompetitorAccount, CompetitorDataset, CompetitorVideo


class MockCompetitorReader:
    def read_dataset(self) -> CompetitorDataset:
        accounts = [
            CompetitorAccount(
                source_key=f"mock-competitor-{number:02d}",
                platform="douyin",
                name=f"【MOCK 竞品】装修观察号 {number:02d}",
                follower_count=None if number % 7 == 0 else number * 1423,
                direction="装修巡检与工艺说明",
                notes="虚构账号，素材信息用于测试。",
            )
            for number in range(1, 21)
        ]
        videos = [
            CompetitorVideo(
                source_key=f"mock-competitor-video-{number:03d}",
                account_key=accounts[(number - 1) % len(accounts)].source_key,
                url=f"https://competitor.example/mock-video/{number:03d}",
                views=None if number % 10 == 0 else number * 371,
                likes=number * 17,
                comments=None if number % 6 == 0 else number % 41,
                collected_at=datetime(2026, 7, 1, tzinfo=UTC) + timedelta(days=number),
            )
            for number in range(1, 101)
        ]
        return CompetitorDataset(accounts=accounts, videos=videos)
