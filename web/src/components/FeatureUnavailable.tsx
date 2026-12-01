import { Empty, Flex, Typography, theme } from "antd";

interface FeatureUnavailableProps {
  title: string;
  description: string;
}

export function FeatureUnavailable({ title, description }: FeatureUnavailableProps) {
  const { token } = theme.useToken();

  return (
    <Flex component="main" align="center" justify="center" style={{ flex: 1, padding: token.paddingLG }}>
      <Empty description={
        <>
          <Typography.Title level={2}>{title}</Typography.Title>
          <Typography.Paragraph type="secondary">{description}</Typography.Paragraph>
        </>
      } />
    </Flex>
  );
}
